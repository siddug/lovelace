"""Telegram entry point — receives messages via Telegram bot."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class TelegramEntryPoint:
    """Telegram bot entry point.

    Handles text, voice, image, and document messages.
    Voice files are transcribed (if configured), images are described.
    All messages create or resume tasks via the orchestrator.
    """

    def __init__(
        self,
        token: str,
        allowed_users: list[int] | None = None,
    ):
        self._token = token
        self._allowed_users = set(allowed_users) if allowed_users else None
        self._orchestrator: Any = None
        self._application: Any = None
        # Map chat_id → task_id for conversation continuity
        self._chat_tasks: dict[int, str] = {}

    @property
    def name(self) -> str:
        return "telegram"

    async def start(self, orchestrator: Any) -> None:
        """Start the Telegram bot."""
        try:
            from telegram import Update
            from telegram.ext import (
                ApplicationBuilder,
                CommandHandler,
                MessageHandler,
                filters,
            )
        except ImportError:
            logger.error(
                "python-telegram-bot not installed. "
                "Install with: pip install python-telegram-bot"
            )
            return

        self._orchestrator = orchestrator
        self._application = (
            ApplicationBuilder()
            .token(self._token)
            .build()
        )

        # Handlers
        self._application.add_handler(CommandHandler("start", self._cmd_start))
        self._application.add_handler(CommandHandler("new", self._cmd_new))
        self._application.add_handler(CommandHandler("status", self._cmd_status))
        self._application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_text)
        )
        self._application.add_handler(
            MessageHandler(filters.VOICE | filters.AUDIO, self._handle_voice)
        )
        self._application.add_handler(
            MessageHandler(filters.PHOTO, self._handle_image)
        )
        self._application.add_handler(
            MessageHandler(filters.Document.ALL, self._handle_document)
        )

        await self._application.initialize()
        await self._application.start()
        await self._application.updater.start_polling()
        logger.info("Telegram entry point started")

    async def stop(self) -> None:
        """Stop the Telegram bot."""
        if self._application:
            await self._application.updater.stop()
            await self._application.stop()
            await self._application.shutdown()
            logger.info("Telegram entry point stopped")

    def _is_allowed(self, user_id: int) -> bool:
        if self._allowed_users is None:
            return True
        return user_id in self._allowed_users

    async def _get_or_create_task(self, chat_id: int, title: str = "") -> str:
        """Get the current task for a chat, or create a new one."""
        if chat_id in self._chat_tasks:
            return self._chat_tasks[chat_id]

        task_id = await self._orchestrator.create_task(
            title=title or f"Telegram chat {chat_id}",
            trigger="telegram",
            approval_mode="semi_auto",
        )
        self._chat_tasks[chat_id] = task_id
        return task_id

    async def _cmd_start(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            await update.message.reply_text("Not authorized.")
            return
        await update.message.reply_text(
            "Hello! I'm Lovelace. Send me a message and I'll work on it.\n\n"
            "Commands:\n"
            "/new — Start a new task\n"
            "/status — Show current task status"
        )

    async def _cmd_new(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            return
        chat_id = update.effective_chat.id
        # Clear current task to force a new one
        self._chat_tasks.pop(chat_id, None)
        await update.message.reply_text("New task started. Send me your request.")

    async def _cmd_status(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            return
        chat_id = update.effective_chat.id
        if chat_id not in self._chat_tasks:
            await update.message.reply_text("No active task. Send a message to start one.")
            return

        from lovelace.db.models import tasks
        from sqlalchemy import select

        task_id = self._chat_tasks[chat_id]
        task = await self._orchestrator.db.fetch_one(
            select(tasks).where(tasks.c.id == task_id)
        )
        if task:
            await update.message.reply_text(
                f"Task: {task['title']}\n"
                f"Status: {task['status']}\n"
                f"Tokens: {task.get('tokens_used', 0):,}\n"
                f"ID: {task_id[:8]}..."
            )
        else:
            await update.message.reply_text("Task not found.")

    async def _handle_text(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            return

        chat_id = update.effective_chat.id
        text = update.message.text

        task_id = await self._get_or_create_task(chat_id, title=text[:80])
        await update.message.reply_text("Working on it...")

        try:
            result = await self._orchestrator.run_task(task_id, text)
            response = result.final_message or "(no response)"
            # Telegram has a 4096 char limit
            if len(response) > 4000:
                response = response[:4000] + "\n\n[truncated]"
            await update.message.reply_text(response)
        except Exception as e:
            logger.error(f"Telegram task error: {e}")
            await update.message.reply_text(f"Error: {e}")

    async def _handle_voice(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            return

        chat_id = update.effective_chat.id

        # Download voice file
        voice = update.message.voice or update.message.audio
        file = await context.bot.get_file(voice.file_id)

        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            await file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        # Save to sandbox for agent to process
        task_id = await self._get_or_create_task(chat_id, title="Voice message")

        try:
            sandbox_path = f"/workspace/voice_{voice.file_id}.ogg"
            with open(tmp_path, "rb") as f:
                voice_data = f.read()

            # Write to sandbox
            if self._orchestrator._execution_sandbox:
                await self._orchestrator._execution_sandbox.write_file(
                    sandbox_path, voice_data.decode("latin-1")
                )

            message = (
                f"[Voice message received. Audio file saved at {sandbox_path}. "
                f"Duration: {voice.duration}s. "
                f"Please process this voice message — transcribe it if possible, "
                f"then respond to the user's request.]"
            )

            await update.message.reply_text("Processing voice message...")
            result = await self._orchestrator.run_task(task_id, message)
            response = result.final_message or "(no response)"
            if len(response) > 4000:
                response = response[:4000] + "\n\n[truncated]"
            await update.message.reply_text(response)
        except Exception as e:
            logger.error(f"Voice handling error: {e}")
            await update.message.reply_text(f"Error processing voice: {e}")
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    async def _handle_image(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            return

        chat_id = update.effective_chat.id

        # Get the highest resolution photo
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)

        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            await file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        task_id = await self._get_or_create_task(chat_id, title="Image message")

        try:
            sandbox_path = f"/workspace/image_{photo.file_id}.jpg"

            # Write to sandbox
            if self._orchestrator._execution_sandbox:
                with open(tmp_path, "rb") as f:
                    img_data = f.read()
                await self._orchestrator._execution_sandbox.write_file(
                    sandbox_path, img_data.decode("latin-1")
                )

            caption = update.message.caption or ""
            message = (
                f"[Image received. Saved at {sandbox_path}. "
                f"Size: {photo.width}x{photo.height}. "
                f"{f'Caption: {caption}' if caption else 'No caption.'} "
                f"Please analyze this image and respond to the user.]"
            )

            await update.message.reply_text("Processing image...")
            result = await self._orchestrator.run_task(task_id, message)
            response = result.final_message or "(no response)"
            if len(response) > 4000:
                response = response[:4000] + "\n\n[truncated]"
            await update.message.reply_text(response)
        except Exception as e:
            logger.error(f"Image handling error: {e}")
            await update.message.reply_text(f"Error processing image: {e}")
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    async def _handle_document(self, update: Any, context: Any) -> None:
        if not self._is_allowed(update.effective_user.id):
            return

        chat_id = update.effective_chat.id
        doc = update.message.document
        file = await context.bot.get_file(doc.file_id)

        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            await file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        task_id = await self._get_or_create_task(chat_id, title=f"Document: {doc.file_name}")

        try:
            sandbox_path = f"/workspace/{doc.file_name}"

            if self._orchestrator._execution_sandbox:
                with open(tmp_path, "rb") as f:
                    file_data = f.read()
                # Try text, fall back to binary note
                try:
                    text_content = file_data.decode("utf-8")
                    await self._orchestrator._execution_sandbox.write_file(
                        sandbox_path, text_content
                    )
                except UnicodeDecodeError:
                    await self._orchestrator._execution_sandbox.write_file(
                        sandbox_path, file_data.decode("latin-1")
                    )

            caption = update.message.caption or ""
            message = (
                f"[Document received: {doc.file_name} ({doc.file_size} bytes, MIME: {doc.mime_type}). "
                f"Saved at {sandbox_path}. "
                f"{f'Caption: {caption}' if caption else ''} "
                f"Please process this document and respond.]"
            )

            await update.message.reply_text(f"Processing document: {doc.file_name}...")
            result = await self._orchestrator.run_task(task_id, message)
            response = result.final_message or "(no response)"
            if len(response) > 4000:
                response = response[:4000] + "\n\n[truncated]"
            await update.message.reply_text(response)
        except Exception as e:
            logger.error(f"Document handling error: {e}")
            await update.message.reply_text(f"Error processing document: {e}")
        finally:
            Path(tmp_path).unlink(missing_ok=True)
