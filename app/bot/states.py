"""Conversation states for free-text input (captions, times, preset text, time zone)."""

from aiogram.fsm.state import State, StatesGroup


class Input(StatesGroup):
    caption = State()  # data: media_id, ctx, card_chat, card_msg, prompt_msg
    schedule = State()  # data: media_id, ctx, card_chat, card_msg, prompt_msg
    preset_name = State()  # data: prompt_msg
    preset_template = State()  # data: preset_id | name, prompt_msg
    group_name = State()
    group_tags = State()  # data: group_id | name, prompt_msg
    timezone = State()
    auto_time = State()  # V2.4 data: media_id, ctx, prompt_msg
