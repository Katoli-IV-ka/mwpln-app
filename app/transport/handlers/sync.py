from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.domain.entities.manual_sync import SyncMode, SyncPreview
from app.infrastructure.sync.notion_sync import NotionSync
from app.messages import Sync

router = Router()


def _mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=Sync.BUTTON_NORMAL, callback_data="sync:select:normal")],
        [InlineKeyboardButton(text=Sync.BUTTON_NOTION, callback_data="sync:select:notion")],
        [InlineKeyboardButton(text=Sync.BUTTON_TELEGRAM, callback_data="sync:select:telegram")],
        [InlineKeyboardButton(text=Sync.BUTTON_CANCEL, callback_data="sync:cancel")],
    ])


def _preview_keyboard(preview: SyncPreview) -> InlineKeyboardMarkup:
    mode, create_count, update_count, archive_count = preview.signature()
    signature = f"{create_count}:{update_count}:{archive_count}"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=Sync.BUTTON_CONFIRM,
            callback_data=f"sync:confirm:{mode}:{signature}",
        )],
        [InlineKeyboardButton(text=Sync.BUTTON_CANCEL, callback_data="sync:cancel")],
    ])


def _parse_mode(value: str | None) -> SyncMode | None:
    try:
        return SyncMode(value or "")
    except ValueError:
        return None


def _parse_confirm(value: str | None) -> tuple[SyncMode, tuple[int, int, int]] | None:
    parts = (value or "").split(":")
    if len(parts) != 6 or parts[:2] != ["sync", "confirm"]:
        return None
    mode = _parse_mode(parts[2])
    if mode is None:
        return None
    try:
        return mode, (int(parts[3]), int(parts[4]), int(parts[5]))
    except ValueError:
        return None


async def _run_and_reply(message: Message, notion_sync: NotionSync, mode: SyncMode) -> None:
    try:
        result = await notion_sync.run_manual_sync(message.from_user.id, mode)
    except RuntimeError as exc:
        await message.answer(str(exc))
        return
    except Exception:
        await message.answer("Не удалось синхронизировать задачи. Попробуйте ещё раз.")
        return
    await message.answer(
        Sync.manual_done(result.create_count, result.update_count, result.archive_count)
    )


@router.message(Command("fs"))
async def cmd_fast_sync(message: Message, notion_sync: NotionSync) -> None:
    if message.from_user:
        await _run_and_reply(message, notion_sync, SyncMode.NORMAL)


@router.message(Command("sync"))
async def cmd_sync(message: Message) -> None:
    if message.from_user:
        await message.answer(Sync.MENU, reply_markup=_mode_keyboard())


@router.callback_query(F.data.startswith("sync:select:"))
async def on_mode(callback: CallbackQuery, notion_sync: NotionSync) -> None:
    if not callback.message:
        return
    mode = _parse_mode((callback.data or "").rsplit(":", 1)[-1])
    if mode is None:
        await callback.answer()
        return
    if mode is SyncMode.NORMAL:
        try:
            result = await notion_sync.run_manual_sync(callback.from_user.id, mode)
        except RuntimeError as exc:
            await callback.message.edit_text(str(exc))
        except Exception:
            await callback.message.edit_text("Не удалось синхронизировать задачи. Попробуйте ещё раз.")
        else:
            await callback.message.edit_text(
                Sync.manual_done(result.create_count, result.update_count, result.archive_count)
            )
        await callback.answer()
        return
    try:
        preview = await notion_sync.preview_manual_sync(callback.from_user.id, mode)
    except RuntimeError as exc:
        await callback.message.edit_text(str(exc))
    except Exception:
        await callback.message.edit_text("Не удалось подготовить синхронизацию. Попробуйте ещё раз.")
    else:
        await callback.message.edit_text(
            Sync.preview(mode.value, preview.create_count, preview.update_count, preview.archive_count),
            reply_markup=_preview_keyboard(preview),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("sync:confirm:"))
async def on_confirm(callback: CallbackQuery, notion_sync: NotionSync) -> None:
    if not callback.message:
        return
    parsed = _parse_confirm(callback.data)
    if parsed is None:
        await callback.answer()
        return
    mode, expected = parsed
    try:
        preview = await notion_sync.preview_manual_sync(callback.from_user.id, mode)
    except RuntimeError as exc:
        await callback.message.edit_text(str(exc))
    except Exception:
        await callback.message.edit_text("Не удалось подготовить синхронизацию. Попробуйте ещё раз.")
    else:
        actual = (preview.create_count, preview.update_count, preview.archive_count)
        if actual != expected:
            await callback.message.edit_text(
                Sync.PREVIEW_CHANGED + "\n\n" + Sync.preview(mode.value, *actual),
                reply_markup=_preview_keyboard(preview),
            )
        else:
            try:
                result = await notion_sync.run_manual_sync(callback.from_user.id, mode)
            except Exception:
                await callback.message.edit_text("Не удалось синхронизировать задачи. Попробуйте ещё раз.")
            else:
                await callback.message.edit_text(
                    Sync.manual_done(result.create_count, result.update_count, result.archive_count)
                )
    await callback.answer()


@router.callback_query(F.data == "sync:cancel")
async def on_cancel(callback: CallbackQuery) -> None:
    if callback.message:
        await callback.message.edit_text(Sync.CANCELLED)
    await callback.answer()
