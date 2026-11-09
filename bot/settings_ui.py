"""/설정 panel: an embed only the caller sees, toggle buttons, and a modal for the percentages."""
import re
from collections.abc import Awaitable, Callable

import discord

from bot.settings import apply_changes, is_admin

_NUM_RE = re.compile(r"-?\d+")


def parse_percent(text: str) -> int | None:
    m = _NUM_RE.search(text or "")
    return None if m is None else max(0, min(100, int(m.group())))


def _onoff(v: bool) -> str:
    return "켜짐" if v else "꺼짐"


def settings_embed(s: dict) -> discord.Embed:
    paused = bool(s.get("paused"))
    e = discord.Embed(title="윤수봇 설정", description="버튼으로 켜고 끄고, 확률은 '확률 바꾸기'로 입력",
                      color=0xE03131 if paused else 0xF5C518)
    e.add_field(name="상태", value="🔴 중지됨 (모든 기능 정지)" if paused else "🟢 작동 중", inline=False)
    e.add_field(name="GIF", value=f"{_onoff(s['gif_enabled'])} · {round(s['gif_probability'] * 100)}%")
    e.add_field(name="이모지 반응", value=f"{_onoff(s['reaction_enabled'])} · {round(s['reaction_probability'] * 100)}%")
    e.add_field(name="답장에 이모지", value=_onoff(s["emoji_enabled"]))
    e.add_field(name="스티커", value=f"{_onoff(s.get('sticker_enabled', True))} · {round(float(s.get('sticker_probability', 0.15)) * 100)}%")
    return e


Save = Callable[[dict], Awaitable[None]]


class PercentModal(discord.ui.Modal, title="확률 바꾸기"):
    def __init__(self, settings: dict, save: Save):
        super().__init__()
        self._settings, self._save = settings, save
        self.gif = discord.ui.TextInput(label="GIF 확률 (0~100)", default=str(round(settings["gif_probability"] * 100)),
                                        max_length=3, required=False)
        self.reaction = discord.ui.TextInput(label="이모지 반응 확률 (0~100)",
                                             default=str(round(settings["reaction_probability"] * 100)),
                                             max_length=3, required=False)
        self.add_item(self.gif)
        self.add_item(self.reaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        new = apply_changes(self._settings, gif_percent=parse_percent(self.gif.value),
                            reaction_percent=parse_percent(self.reaction.value))
        await self._save(new)
        await interaction.response.edit_message(embed=settings_embed(new), view=SettingsView(new, self._save))


class SettingsView(discord.ui.View):
    def __init__(self, settings: dict, save: Save):
        super().__init__(timeout=300)
        self._settings, self._save = settings, save
        self.gif_btn.label = f"GIF {_onoff(settings['gif_enabled'])}"
        self.reaction_btn.label = f"이모지 반응 {_onoff(settings['reaction_enabled'])}"
        self.emoji_btn.label = f"답장 이모지 {_onoff(settings['emoji_enabled'])}"
        for btn, on in ((self.gif_btn, settings["gif_enabled"]), (self.reaction_btn, settings["reaction_enabled"]),
                        (self.emoji_btn, settings["emoji_enabled"])):
            btn.style = discord.ButtonStyle.success if on else discord.ButtonStyle.secondary
        self.sticker_btn.label = f"스티커 {_onoff(settings.get('sticker_enabled', True))}"
        self.sticker_btn.style = discord.ButtonStyle.success if settings.get("sticker_enabled", True) else discord.ButtonStyle.secondary
        paused = bool(settings.get("paused"))
        self.pause_btn.label = "윤수봇 재개" if paused else "윤수봇 중지"
        self.pause_btn.style = discord.ButtonStyle.success if paused else discord.ButtonStyle.danger  # danger = red

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if is_admin(interaction.user.id):
            return True
        await interaction.response.send_message("이 설정은 관리자만 쓸 수 있음", ephemeral=True)
        return False

    async def _toggle(self, interaction: discord.Interaction, **change) -> None:
        new = apply_changes(self._settings, **change)
        await self._save(new)
        await interaction.response.edit_message(embed=settings_embed(new), view=SettingsView(new, self._save))

    @discord.ui.button(label="GIF")
    async def gif_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, gif=not self._settings["gif_enabled"])

    @discord.ui.button(label="이모지 반응")
    async def reaction_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, reaction=not self._settings["reaction_enabled"])

    @discord.ui.button(label="답장 이모지")
    async def emoji_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, emoji=not self._settings["emoji_enabled"])

    @discord.ui.button(label="확률 바꾸기", style=discord.ButtonStyle.primary)
    async def percent_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(PercentModal(self._settings, self._save))

    @discord.ui.button(label="스티커", row=1)
    async def sticker_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, sticker=not self._settings.get("sticker_enabled", True))

    @discord.ui.button(label="윤수봇 중지", style=discord.ButtonStyle.danger, row=1)
    async def pause_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, paused=not self._settings.get("paused", False))
