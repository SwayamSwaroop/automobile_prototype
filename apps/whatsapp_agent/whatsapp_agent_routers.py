from typing import Annotated
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from apps.settings.databases.postgres_db_connection import get_db
from apps.settings.config import get_settings
from apps.shared.exceptions import ConflictError, NotFoundError, ForbiddenError
from apps.shared.utils import utcnow
from .whatsapp_agent_auth import Principal, principal, require_manager, agent_settings
from .whatsapp_agent_models import Chat,Member,Message,ServiceRequest,Audit
from .whatsapp_agent_schemas import GroupCreate,ChatCreate,MemberInput,MessageInput,ModeInput,GroupUpdate,RequestInput,RequestUpdate
from . import whatsapp_agent_services as svc, whatsapp_agent_ai as ai

router=APIRouter(prefix='/whatsapp-agent',tags=['WhatsApp agent'])
DB=Annotated[AsyncSession,Depends(get_db)]
User=Annotated[Principal,Depends(principal)]


def ok(data): return {'message':'success','data':data,'code':'OK'}


@router.get('/me')
async def me(p:User):
    cfg=agent_settings()
    return ok({'user_id':p.user_id,'dealer_id':p.dealer_id,'role':p.role,'mock_ai':cfg.wa_agent_mock_ai,'dry_run':get_settings().WA_DRY_RUN,'transport_enabled':cfg.wa_agent_enabled and p.dealer_id==cfg.wa_agent_dealer_id,'auto_reply_enabled':cfg.wa_agent_auto_reply})


@router.get('/staff')
async def staff(p:User):
    require_manager(p)
    return ok([{'user_id':x.user_id,'role':x.role} for x in agent_settings().wa_agent_principals if x.dealer_id==p.dealer_id])


@router.get('/chats')
async def chats(db:DB,p:User,kind:str|None=None,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):
    async with db.begin():
        await svc.active_dealer(db,p.dealer_id)
        q=svc.visible(p)
        if kind: q=q.where(Chat.kind==kind)
        return ok([svc.row(c) for c in (await db.scalars(q.order_by(Chat.created_at.desc(),Chat.id).limit(limit).offset(offset))).all()])


@router.post('/chats',status_code=201)
async def create_chat(body:ChatCreate,db:DB,p:User):
    async with db.begin(): return ok(await svc.create(db,p,body,'customer'))


@router.post('/groups',status_code=201)
async def create_group(body:GroupCreate,db:DB,p:User):
    async with db.begin(): return ok(await svc.create(db,p,body,'body_shop'))


@router.get('/chats/{chat_id}')
async def detail(chat_id:str,db:DB,p:User):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        members=(await db.scalars(select(Member).where(Member.chat_id==c.id))).all()
        return ok({**svc.row(c),'members':[svc.row(m) for m in members]})


@router.patch('/groups/{chat_id}')
async def update_group(chat_id:str,body:GroupUpdate,db:DB,p:User):
    require_manager(p)
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        if c.kind!='body_shop': raise ConflictError('Not an internal group')
        if 'promised_date' in body.model_fields_set: c.promised_date=str(body.promised_date) if body.promised_date else None
        if 'status' in body.model_fields_set: c.status=body.status
        svc.audit(db,c,p.user_id,'group_updated',body.model_dump(mode='json',exclude_unset=True))
        return ok(svc.row(c))


@router.post('/chats/{chat_id}/members')
async def add_member(chat_id:str,body:MemberInput,db:DB,p:User):
    require_manager(p); svc.valid_member(p,body.user_id)
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        if not await db.get(Member,(c.id,body.user_id)):
            db.add(Member(chat_id=c.id,user_id=body.user_id)); svc.audit(db,c,p.user_id,'member_added',{'user_id':body.user_id})
        return ok({'user_id':body.user_id})


@router.delete('/chats/{chat_id}/members/{user_id}')
async def remove_member(chat_id:str,user_id:str,db:DB,p:User):
    require_manager(p)
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        m=await db.get(Member,(c.id,user_id))
        if m: await db.delete(m); svc.audit(db,c,p.user_id,'member_removed',{'user_id':user_id})
        return ok({'user_id':user_id,'removed':bool(m)})


@router.get('/chats/{chat_id}/messages')
async def messages(chat_id:str,db:DB,p:User,limit:int=Query(50,ge=1,le=100),before:str|None=None):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        return ok(await svc.history(db,c.id,limit,before))


@router.post('/chats/{chat_id}/messages')
async def send(chat_id:str,body:MessageInput,db:DB,p:User):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        if c.kind=='customer': await svc.check_send(db,c)
        m,new=await svc.add_message(db,c,p.user_id,body)
        data=svc.row(m); mid=m.id; customer=c.kind=='customer'
        if new and customer and c.mode=='auto':
            c.mode='human'; svc.audit(db,c,p.user_id,'human_takeover')
    if customer and data['status']=='pending': data=await svc.dispatch(db,mid,chat_id)
    return ok(data)


@router.post('/chats/{chat_id}/mode')
async def set_mode(chat_id:str,body:ModeInput,db:DB,p:User):
    require_manager(p)
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        if c.kind!='customer' or c.status!='open': raise ConflictError('Mode only available for open customer chats')
        if body.mode=='auto' and c.automation_opted_out: raise ConflictError('Customer opted out of automation')
        if body.mode=='auto' and (not agent_settings().wa_agent_auto_reply or (agent_settings().wa_agent_mock_ai and not get_settings().WA_DRY_RUN)): raise ConflictError('Enable WA_AGENT_AUTO_REPLY; mock AI is only allowed with WA_DRY_RUN')
        c.mode=body.mode; svc.audit(db,c,p.user_id,'mode_changed',{'mode':body.mode})
        return ok(svc.row(c))


@router.post('/chats/{chat_id}/suggest')
async def suggest(chat_id:str,db:DB,p:User):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        hist=await svc.history(db,c.id,20); kind=c.kind
    result,usage=await ai.suggest(hist,kind)
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        svc.audit(db,c,p.user_id,'suggestion',{'category':result.category,'usage':usage})
    return ok({**result.model_dump(),'usage':usage,'requires_confirmation':True})


@router.get('/chats/{chat_id}/requests')
async def requests(chat_id:str,db:DB,p:User):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        return ok([svc.row(r) for r in (await db.scalars(select(ServiceRequest).where(ServiceRequest.chat_id==c.id).order_by(ServiceRequest.created_at.desc()).limit(100))).all()])


@router.post('/chats/{chat_id}/requests',status_code=201)
async def create_request(chat_id:str,body:RequestInput,db:DB,p:User):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        if c.status!='open': raise ConflictError('Chat is closed')
        if body.assigned_to:
            svc.valid_member(p,body.assigned_to)
            if not await db.get(Member,(c.id,body.assigned_to)): raise ForbiddenError('Assignee must be a chat member')
        r=ServiceRequest(chat_id=c.id,category=body.category,details=body.details,assigned_to=body.assigned_to,created_by=p.user_id)
        db.add(r); await db.flush(); svc.audit(db,c,p.user_id,'request_created',{'request_id':r.id})
        return ok(svc.row(r))


@router.patch('/chats/{chat_id}/requests/{request_id}')
async def update_request(chat_id:str,request_id:str,body:RequestUpdate,db:DB,p:User):
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id,True)
        r=await db.scalar(select(ServiceRequest).where(ServiceRequest.id==request_id,ServiceRequest.chat_id==c.id).with_for_update())
        if not r: raise NotFoundError('Request not found')
        if p.role!='manager' and r.assigned_to!=p.user_id: raise ForbiddenError('Only manager or assignee can update')
        allowed={'new':{'in_progress','cancelled'},'in_progress':{'completed','cancelled'},'completed':set(),'cancelled':set()}
        if r.status!=body.status and body.status not in allowed[r.status]: raise ConflictError('Invalid request transition')
        r.status=body.status; r.updated_at=utcnow(); svc.audit(db,c,p.user_id,'request_status',{'request_id':r.id,'status':r.status})
        return ok(svc.row(r))


@router.get('/chats/{chat_id}/audit')
async def audit(chat_id:str,db:DB,p:User):
    require_manager(p)
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        return ok([svc.row(a) for a in (await db.scalars(select(Audit).where(Audit.chat_id==c.id).order_by(Audit.created_at.desc()).limit(100))).all()])


@router.post('/groups/{chat_id}/photos',status_code=201,openapi_extra={'requestBody':{'required':True,'content':{kind:{'schema':{'type':'string','format':'binary'}} for kind in ('image/jpeg','image/png','image/webp')}}})
async def photo_upload(chat_id:str,request:Request,db:DB,p:User,request_key:str=Query(min_length=8,max_length=100),caption:str=Query(default='',max_length=1000)):
    """Raw image bytes; authenticated; no public static link. Idempotency is content-bound."""
    import hashlib
    from . import whatsapp_agent_media as media
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        if c.kind!='body_shop': raise ConflictError('Internal groups only')
    content,kind=await media.read_photo(request)
    digest=hashlib.sha256(content).hexdigest()
    path=None
    try:
        async with db.begin():
            c=await svc.get_chat(db,p,chat_id,True)
            if c.kind!='body_shop' or c.status!='open': raise ConflictError('Open internal groups only')
            existing=await db.scalar(select(Message).where(Message.chat_id==chat_id,Message.request_key==request_key))
            if existing:
                if existing.author!=p.user_id or existing.text!=caption or (existing.media or {}).get('sha256')!=digest: raise ConflictError('Request key already used')
                return ok(svc.row(existing))
            m=Message(chat_id=chat_id,author=p.user_id,direction='internal',text=caption,request_key=request_key,status='recorded',media={'type':'photo','mime_type':kind,'bytes':len(content),'sha256':digest})
            db.add(m); await db.flush()
            path=await media.write_photo(m.id,content)
            svc.audit(db,c,p.user_id,'photo_uploaded',{'message_id':m.id,'bytes':len(content)})
            result=svc.row(m)
        return ok(result)
    except Exception:
        if path is not None: path.unlink(missing_ok=True)
        raise


@router.get('/groups/{chat_id}/photos/{message_id}',response_class=FileResponse)
async def photo_download(chat_id:str,message_id:str,db:DB,p:User):
    from . import whatsapp_agent_media as media
    async with db.begin():
        c=await svc.get_chat(db,p,chat_id)
        if c.kind!='body_shop': raise NotFoundError('Photo not found')
        m=await db.scalar(select(Message).where(Message.chat_id==c.id,Message.id==message_id))
        if not m or (m.media or {}).get('type')!='photo': raise NotFoundError('Photo not found')
        kind=m.media['mime_type'];mid=m.id
    path=media.path_for(mid)
    if not path.is_file(): raise NotFoundError('Photo file unavailable')
    ext={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}[kind]
    return FileResponse(path,media_type=kind,filename=mid+'.'+ext,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
