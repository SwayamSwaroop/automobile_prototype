"""Database operations and WhatsApp dispatch; never trust client-supplied tenant IDs."""
from datetime import timedelta
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from apps.dealers.dealer_models import VoiceDealer
from apps.shared.exceptions import NotFoundError, ForbiddenError, ConflictError, AppError
from apps.shared.utils import utcnow, normalize_phone
from apps.settings.config import get_settings
from apps.whatsapp_module import whatsapp_client, whatsapp_services
from apps.whatsapp_module.whatsapp_schemas import OutboundAction
from .whatsapp_agent_auth import agent_settings, require_manager
from .whatsapp_agent_models import Chat, Member, Message, ServiceRequest, Audit, uid


def row(obj):
    return {c.name: (v.isoformat()+'Z' if c.name.endswith('_at') and v is not None else v) for c in obj.__table__.columns if (v:=getattr(obj,c.name)) is not None}


def audit(db, chat, actor, action, data=None):
    db.add(Audit(chat_id=chat.id,actor=actor,action=action,data=data or {}))


async def active_dealer(db, dealer_id):
    if not await db.scalar(select(VoiceDealer.dealer_id).where(VoiceDealer.dealer_id==dealer_id,VoiceDealer.is_active.is_(True))):
        raise ForbiddenError('Dealership unavailable')


def valid_member(p, user_id):
    if not any(x.dealer_id==p.dealer_id and x.user_id==user_id for x in agent_settings().wa_agent_principals):
        raise NotFoundError('Staff member not found in dealership')


def visible(p):
    q=select(Chat).where(Chat.dealer_id==p.dealer_id)
    if p.role!='manager':
        q=q.where(Chat.id.in_(select(Member.chat_id).where(Member.user_id==p.user_id)))
    return q


async def get_chat(db,p,chat_id,lock=False):
    await active_dealer(db,p.dealer_id)
    q=visible(p).where(Chat.id==chat_id)
    if lock: q=q.with_for_update()
    chat=await db.scalar(q)
    if not chat: raise NotFoundError('Chat not found')
    return chat


async def create(db,p,body,kind):
    require_manager(p)
    await active_dealer(db,p.dealer_id)
    members=set(body.member_ids)|{p.user_id}
    for m in members: valid_member(p,m)
    kwargs={'phone':normalize_phone(body.phone)} if kind=='customer' else {'job_ref':body.job_ref,'outlet_ref':body.outlet_ref,'promised_date':str(body.promised_date) if body.promised_date else None}
    chat=Chat(dealer_id=p.dealer_id,kind=kind,title=body.title,created_by=p.user_id,**kwargs)
    db.add(chat); await db.flush()
    db.add_all([Member(chat_id=chat.id,user_id=m) for m in sorted(members)])
    audit(db,chat,p.user_id,'created')
    await db.flush()
    return row(chat)


async def history(db,chat_id,limit=50,before=None):
    q=select(Message).where(Message.chat_id==chat_id)
    if before:
        from sqlalchemy import tuple_
        anchor=await db.scalar(select(Message).where(Message.chat_id==chat_id,Message.id==before))
        if not anchor: raise NotFoundError('Message cursor not found')
        q=q.where(tuple_(Message.recorded_at,Message.id)<(anchor.recorded_at,anchor.id))
    rows=(await db.scalars(q.order_by(Message.recorded_at.desc(),Message.id.desc()).limit(limit))).all()
    return [row(m) for m in reversed(rows)]


async def add_message(db,chat,actor,body):
    existing=await db.scalar(select(Message).where(Message.chat_id==chat.id,Message.request_key==body.request_key))
    if existing:
        if existing.text!=body.text or existing.author!=actor: raise ConflictError('Request key already used')
        return existing,False
    if chat.status!='open': raise ConflictError('Chat is closed')
    message=Message(chat_id=chat.id,author=actor,direction='internal' if chat.kind=='body_shop' else 'outbound',text=body.text,request_key=body.request_key,status='recorded' if chat.kind=='body_shop' else 'pending')
    db.add(message); await db.flush(); return message,True


async def check_send(db,chat):
    cfg=agent_settings(); settings=get_settings()
    if chat.kind!='customer': raise ConflictError('Only customer chats send to WhatsApp')
    if chat.status!='open': raise ConflictError('Chat is closed')
    if not cfg.wa_agent_enabled or chat.dealer_id!=cfg.wa_agent_dealer_id:
        raise ForbiddenError('WhatsApp transport is not configured for this dealership')
    if not settings.WA_DRY_RUN:
        if not settings.WA_PHONE_NUMBER_ID or not settings.WA_ACCESS_TOKEN: raise AppError('WhatsApp transport is not configured',status_code=503)
        latest=await db.scalar(select(func.max(Message.created_at)).where(Message.chat_id==chat.id,Message.direction=='inbound',Message.status=='received'))
        now=utcnow()
        if not latest or not timedelta(0)<=now-latest<timedelta(hours=24):
            raise ConflictError('Outside 24-hour customer service window; approved template flow required')


async def dispatch(db,message_id,chat_id):
    """Reserve before HTTP. No automatic retries on ambiguous sends (duplicate risk)."""
    async with db.begin():
        chat=await db.scalar(select(Chat).where(Chat.id==chat_id).with_for_update())
        m=await db.scalar(select(Message).where(Message.id==message_id,Message.chat_id==chat_id).with_for_update())
        if m.status!='pending': return row(m)
        await check_send(db,chat)
        m.status='sending'
        phone,text=chat.phone,m.text
    action=OutboundAction(kind='message',to=phone,payload=whatsapp_client.build_text(to=phone,body=text),preview=text,message_type='text')
    provider_id=None
    try:
        provider_id=await whatsapp_client.send(action.payload)
        status='simulated' if get_settings().WA_DRY_RUN else 'sent'
    except Exception:
        status='unknown'  # provider may have accepted request; do not blindly resend
    async with db.begin():
        m=await db.scalar(select(Message).where(Message.id==message_id).with_for_update())
        m.status=status; m.provider_id=provider_id
        if provider_id:
            await whatsapp_services.record_outbound(db,action=action,wa_message_id=provider_id,now=utcnow())
        await db.flush(); return row(m)


async def ingest(db,msg):
    """Called inside the existing signed webhook's inbound transaction."""
    cfg=agent_settings()
    if not cfg.wa_agent_enabled: return None
    if not cfg.wa_agent_dealer_id: raise AppError('Set WA_AGENT_DEALER_ID',status_code=503)
    await active_dealer(db,cfg.wa_agent_dealer_id)
    phone=normalize_phone(msg.from_phone)
    # PostgreSQL atomic upsert protects concurrent first messages.
    stmt=insert(Chat).values(id=uid(),dealer_id=cfg.wa_agent_dealer_id,kind='customer',title=phone,phone=phone,created_by='webhook',created_at=utcnow(),status='open',mode='human',automation_opted_out=False).on_conflict_do_nothing(index_elements=['dealer_id','phone'])
    await db.execute(stmt)
    chat=await db.scalar(select(Chat).where(Chat.dealer_id==cfg.wa_agent_dealer_id,Chat.phone==phone).with_for_update())
    if chat.status=='closed': chat.status='open'; chat.mode='human'
    media=None
    if msg.message_type in {'image','document','audio','video','sticker'}:
        raw=msg.raw.get(msg.message_type,{})
        media={'type':msg.message_type,'id':raw.get('id'),'mime_type':raw.get('mime_type')}
    db.add(Message(chat_id=chat.id,author='customer',direction='inbound',text=msg.text or f'[{msg.message_type}]',media=media,provider_id=msg.wa_message_id,status='simulated_received' if get_settings().WA_DRY_RUN else 'received',created_at=msg.event_at))
    from .whatsapp_agent_ai import guard_reason
    reason=guard_reason(msg.text or '')
    if reason=='opt_out': chat.automation_opted_out=True
    if (msg.text or '').strip().lower() in {'start','subscribe','opt in'} and chat.automation_opted_out:
        chat.automation_opted_out=False; audit(db,chat,'webhook','automation_opt_in')
    if reason or media:
        chat.mode='human'; audit(db,chat,'webhook','handoff',{'reason':reason or 'media_requires_review'})
    await db.flush()
    return chat.id


async def sync_status(db,status):
    if not agent_settings().wa_agent_enabled: return
    m=await db.scalar(select(Message).where(Message.provider_id==status.wa_message_id,Message.direction=='outbound'))
    if m and status.status in {'sent','delivered','read','failed'}:
        rank={'pending':0,'sending':0,'unknown':0,'sent':1,'delivered':2,'read':3,'failed':4}
        if m.status!='simulated' and (status.status!='failed' or m.status not in {'delivered','read'}) and rank.get(status.status,0)>rank.get(m.status,0):
            m.status=status.status


async def auto_reply(db,chat_id,source_id):
    """Opt-in, bounded inline reply. Recheck mode and latest inbound after model call."""
    from .whatsapp_agent_ai import suggest
    from .whatsapp_agent_schemas import MessageInput
    cfg=agent_settings()
    if not cfg.wa_agent_auto_reply or (cfg.wa_agent_mock_ai and not get_settings().WA_DRY_RUN): return
    async with db.begin():
        chat=await db.scalar(select(Chat).where(Chat.id==chat_id))
        if not chat or chat.mode!='auto' or chat.status!='open' or chat.automation_opted_out: return
        count=await db.scalar(select(func.count(Audit.id)).where(Audit.chat_id==chat_id,Audit.actor=='ai',Audit.action=='suggestion',Audit.created_at>=utcnow()-timedelta(hours=24)))
        if count>=cfg.wa_agent_max_auto_per_day:
            chat.mode='human'; audit(db,chat,'ai','rate_limit_handoff'); return
        entries=await history(db,chat_id,20)
    if not entries or entries[-1].get('provider_id')!=source_id: return
    if entries[-1].get('media'): return
    try:
        result,usage=await suggest(entries,'customer')
    except AppError:
        async with db.begin():
            chat=await db.scalar(select(Chat).where(Chat.id==chat_id).with_for_update())
            chat.mode='human'; audit(db,chat,'ai','ai_unavailable')
        return
    async with db.begin():
        chat=await db.scalar(select(Chat).where(Chat.id==chat_id).with_for_update())
        latest=await history(db,chat_id,1)
        if chat.mode!='auto' or chat.status!='open' or chat.automation_opted_out or not latest or latest[-1].get('provider_id')!=source_id: return
        audit(db,chat,'ai','suggestion',{'category':result.category,'usage':usage,'handoff':result.handoff})
        if result.handoff or result.category in {'billing','insurance','complaint'}:
            chat.mode='human'; audit(db,chat,'ai','handoff',{'category':result.category}); return
        # Staff request proposals stay uncommitted; service/sales can ask for missing details.
        if result.request_details:
            audit(db,chat,'ai','request_suggested',{'category':result.category,'details':result.request_details})
        if not result.reply.strip(): return
        await check_send(db,chat)
        import hashlib
        key='auto:'+hashlib.sha256(source_id.encode()).hexdigest()
        m,new=await add_message(db,chat,'ai',MessageInput(text=result.reply,request_key=key))
        mid=m.id
    if new: await dispatch(db,mid,chat_id)
