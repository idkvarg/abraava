from balethon.objects import InlineKeyboard, Message, InlineKeyboardButton
from core.config import FOOTER
from bot.keyboards import create_close_button, create_info_channel_button, create_cancel_button
import logging
import copy
import asyncio

logger = logging.getLogger("ABRAAVA:MESSAGES")

def _prepare_markup(reply_markup, no_close, show_info=False, task_id=None, show_cancel=False):
    if reply_markup is None: reply_markup = []
    if isinstance(reply_markup, list):
        # Create a deep copy to avoid modifying the original list passed by reference
        markup = copy.deepcopy(reply_markup)

        # Flatten and check for close button in all nested lists
        has_close = any(
            str(getattr(btn, 'callback_data', '')).startswith('close')
            for row in markup
            if isinstance(row, list)
            for btn in row
        )

        if not no_close and not has_close:
            if task_id:
                markup.append([create_cancel_button(task_id)])
            elif show_cancel:
                markup.append([InlineKeyboardButton(text="⏹️ لغو عملیات", callback_data="close")])
            elif show_info:
                markup.append([create_info_channel_button()])

            # Final check just in case something was added but not 'close'
            has_close_now = any(
                str(getattr(btn, 'callback_data', '')).startswith('close')
                for row in markup
                if isinstance(row, list)
                for btn in row
            )
            if not has_close_now:
                markup.append([create_close_button()])

        return InlineKeyboard(*markup)
    return reply_markup

async def safe_delete(message, attempt=1):
    if not message:
        logger.debug("safe_delete skipped: message is None")
        return
    if not hasattr(message, "id") or message.id is None:
        logger.debug(f"safe_delete skipped: message has no ID. Type: {type(message)}")
        return

    try:
        logger.debug(f"Attempting to delete message {message.id} in chat {message.chat.id if hasattr(message, 'chat') else 'unknown'}")
        await message.delete()
    except Exception as e:
        err = str(e).lower()
        if "message not found" in err:
            logger.debug(f"safe_delete failed: message {message.id} not found (already deleted?)")
            return
        if ("rate limit" in err or "too many" in err) and attempt < 3:
            wait_time = 0.5 * attempt
            logger.debug(f"Rate limit hit during delete, waiting {wait_time}s before retry {attempt+1}/3")
            await asyncio.sleep(wait_time)
            return await safe_delete(message, attempt + 1)
        logger.debug(f"Safe delete failed for message {message.id} in chat {message.chat.id if hasattr(message, 'chat') else 'unknown'}: {e}")

async def send_message(bot, chat_id, text, reply_markup=None, no_close=False, show_info=False, task_id=None, show_cancel=False):
    markup = _prepare_markup(reply_markup, no_close, show_info, task_id, show_cancel)
    logger.debug(f"Sending new message to chat {chat_id}. Text snippet: {text[:50]}...")
    try:
        msg = await bot.send_message(chat_id, text=f"{text}{FOOTER}", reply_markup=markup)
        if msg: logger.debug(f"New message sent. ID: {msg.id}")
        return msg
    except Exception as e:
        if "too many" in str(e).lower():
            await asyncio.sleep(1)
            return await bot.send_message(chat_id, text=f"{text}{FOOTER}", reply_markup=markup)
        raise

async def edit_message(message, text, reply_markup=None, no_close=False, show_info=False, task_id=None, force_edit=False, show_cancel=False, attempt=1):
    if not message:
        logger.debug("edit_message skipped: message is None")
        return None
    if not hasattr(message, "id") or message.id is None:
        logger.warning(f"edit_message failed: message has no ID. Type: {type(message)}. Falling back to send.")
        return await send_message(message.client if hasattr(message, "client") else None,
                                  message.chat.id if hasattr(message, "chat") else None,
                                  text, reply_markup, no_close, show_info, task_id, show_cancel)

    chat_id = message.chat.id
    message_id = message.id
    markup = _prepare_markup(reply_markup, no_close, show_info, task_id, show_cancel)

    logger.debug(f"Attempting to edit message {message_id} in chat {chat_id} (Attempt {attempt}). Text snippet: {text[:50]}...")
    try:
        # Use direct client call to force editMessageText
        return await message.client.edit_message_text(chat_id=chat_id, message_id=message_id, text=f"{text}{FOOTER}", reply_markup=markup)
    except Exception as e:
        err_msg = str(e).lower()
        logger.debug(f"Edit failed (attempt {attempt}). Chat: {chat_id}, ID: {message_id}. Error: {e}")

        if "message is not modified" in err_msg:
            return message

        # 404 error on Bale often means the message exists but cannot be edited with this method (e.g. photo)
        # We should delete it and send a new one to avoid sticking with an old message.
        if "message not found" in err_msg or "404" in err_msg:
            logger.debug(f"404 error during edit, attempting safe_delete and send_message. ID: {message_id}")
            await safe_delete(message)
            return await send_message(message.client, chat_id, text, reply_markup=markup, no_close=no_close, show_info=show_info, task_id=task_id)

        max_attempts = 10 if force_edit else 3
        if ("rate limit" in err_msg or "too many" in err_msg) and attempt < max_attempts:
            wait_time = 1.1 * attempt
            logger.debug(f"Rate limit hit during edit, waiting {wait_time}s before retry {attempt+1}/{max_attempts}")
            await asyncio.sleep(wait_time)
            return await edit_message(message, text, reply_markup, no_close, show_info, task_id, force_edit, show_cancel, attempt + 1)

        if force_edit:
            logger.error(f"Force edit failed after {attempt} attempts: {e}")
            return message

        logger.warning(f"Failed to edit (attempt {attempt}), sending new: {e}")
        try:
            await safe_delete(message)
        except Exception:
            pass

        return await send_message(message.client, chat_id, text, reply_markup=markup, no_close=no_close, show_info=show_info, task_id=task_id)

async def reply_message(message: Message, text: str, reply_markup=None, show_info=False):
    markup = _prepare_markup(reply_markup, False, show_info)
    return await message.reply(text=f"{text}{FOOTER}", reply_markup=markup)
