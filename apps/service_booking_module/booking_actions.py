"""Bridge from Motorix's existing WhatsApp webhook to the service state machine."""
from sqlalchemy.ext.asyncio import AsyncSession
from apps.service_booking_module.booking_services import process_booking_message
from apps.whatsapp_module import whatsapp_client
from apps.whatsapp_module.whatsapp_schemas import InboundMessage, OutboundAction


async def booking_action_for_message(db: AsyncSession, *, msg: InboundMessage) -> OutboundAction | None:
    reply = await process_booking_message(db, msg=msg)
    if reply is None:
        return None
    return OutboundAction(kind="message", to=msg.from_phone,
                          payload=whatsapp_client.build_text(to=msg.from_phone, body=reply),
                          preview=reply, message_type="text")
