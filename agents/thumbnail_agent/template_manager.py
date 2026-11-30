"""Curated style presets and editable layer defaults for YouTube documentary thumbnails."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.thumbnail_agent.schemas import (
    ThumbnailCompositionSpec,
    ThumbnailOverlayConfig,
    ThumbnailStyle,
    ThumbnailTextLayer,
)


@dataclass(frozen=True, slots=True)
class ThumbnailStylePreset:
    style_id: str
    label: str
    description: str
    background_color: str
    accent_color: str
    headline_color: str
    subtitle_color: str
    gradient_color: str
    gradient_opacity: float
    gradient_direction: str
    contrast: float
    saturation: float
    prompt_suffix: str


STYLE_PRESETS: dict[str, ThumbnailStylePreset] = {
    ThumbnailStyle.PROFESSIONAL_DOCUMENTARY.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.PROFESSIONAL_DOCUMENTARY.value,
        label="Professional Documentary",
        description="High-contrast editorial framing with deep slate shadow scrim and crisp bold title.",
        background_color="#0A101D",
        accent_color="#22D3EE",
        headline_color="#FFFFFF",
        subtitle_color="#CBD5E1",
        gradient_color="#050811",
        gradient_opacity=0.62,
        gradient_direction="bottom",
        contrast=1.10,
        saturation=1.08,
        prompt_suffix="documentary film still, dramatic natural lighting, Leica 35mm depth, rich textures, no embedded text",
    ),
    ThumbnailStyle.CINEMATIC.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.CINEMATIC.value,
        label="Cinematic",
        description="Anamorphic film lighting, warm/cool contrast, vignette depth, clean headline zone.",
        background_color="#0B0914",
        accent_color="#F59E0B",
        headline_color="#FFFBEB",
        subtitle_color="#FDE68A",
        gradient_color="#07050D",
        gradient_opacity=0.66,
        gradient_direction="bottom",
        contrast=1.16,
        saturation=1.14,
        prompt_suffix="cinematic widescreen still, rim light, atmospheric haze, shallow depth of field, no text",
    ),
    ThumbnailStyle.EDUCATIONAL.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.EDUCATIONAL.value,
        label="Educational",
        description="Clean analytical contrast, legible hierarchy, subtle top-to-bottom readability scrim.",
        background_color="#0F172A",
        accent_color="#38BDF8",
        headline_color="#FFFFFF",
        subtitle_color="#BAE6FD",
        gradient_color="#091120",
        gradient_opacity=0.55,
        gradient_direction="left",
        contrast=1.06,
        saturation=1.05,
        prompt_suffix="clear illustrative documentary scene, balanced composition, clean subject separation, no text",
    ),
    ThumbnailStyle.TECHNOLOGY_AI.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.TECHNOLOGY_AI.value,
        label="Technology / AI",
        description="Precision engineering tone, cool metallic darks, crisp cyan focal highlight.",
        background_color="#060B16",
        accent_color="#06B6D4",
        headline_color="#F8FAFC",
        subtitle_color="#67E8F9",
        gradient_color="#030712",
        gradient_opacity=0.60,
        gradient_direction="left",
        contrast=1.14,
        saturation=1.12,
        prompt_suffix="precision engineering photography, brushed metal and silicon hardware detail, crisp studio rim light, no text",
    ),
    ThumbnailStyle.NEWS_CURRENT_AFFAIRS.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.NEWS_CURRENT_AFFAIRS.value,
        label="News & Current Affairs",
        description="Urgent editorial framing with strong contrast banner and bold punchy headline.",
        background_color="#111827",
        accent_color="#EF4444",
        headline_color="#FFFFFF",
        subtitle_color="#FCA5A5",
        gradient_color="#090D16",
        gradient_opacity=0.68,
        gradient_direction="bottom",
        contrast=1.18,
        saturation=1.06,
        prompt_suffix="photojournalistic wide shot, urgent atmospheric lighting, authentic realism, no text",
    ),
    ThumbnailStyle.GAMING.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.GAMING.value,
        label="Gaming",
        description="Dynamic high-saturation scene with vivid accent stroke and centered impact text.",
        background_color="#0D1024",
        accent_color="#A855F7",
        headline_color="#FFFFFF",
        subtitle_color="#E9D5FF",
        gradient_color="#080917",
        gradient_opacity=0.58,
        gradient_direction="bottom",
        contrast=1.22,
        saturation=1.28,
        prompt_suffix="dramatic action game key art atmosphere, bold silhouette lighting, vivid highlights, no text",
    ),
    ThumbnailStyle.BUSINESS.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.BUSINESS.value,
        label="Business",
        description="Executive navy slate framing with clean asymmetric subject space and clear serif/sans title.",
        background_color="#0A1628",
        accent_color="#10B981",
        headline_color="#FFFFFF",
        subtitle_color="#A7F3D0",
        gradient_color="#07101E",
        gradient_opacity=0.60,
        gradient_direction="left",
        contrast=1.08,
        saturation=1.04,
        prompt_suffix="modern architectural executive workspace, editorial business photography, crisp daylight, no text",
    ),
    ThumbnailStyle.MINIMALIST.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.MINIMALIST.value,
        label="Minimalist",
        description="Uncluttered composition, generous negative space, single dominant subject and clean type.",
        background_color="#111318",
        accent_color="#E2E8F0",
        headline_color="#FFFFFF",
        subtitle_color="#94A3B8",
        gradient_color="#0B0D12",
        gradient_opacity=0.45,
        gradient_direction="bottom",
        contrast=1.04,
        saturation=0.95,
        prompt_suffix="minimalist architectural photograph, generous negative space, restrained palette, no text",
    ),
    ThumbnailStyle.CUSTOM.value: ThumbnailStylePreset(
        style_id=ThumbnailStyle.CUSTOM.value,
        label="Custom",
        description="User-defined colors, fonts, positioning, overlays, and source composition.",
        background_color="#0F172A",
        accent_color="#22D3EE",
        headline_color="#FFFFFF",
        subtitle_color="#CBD5E1",
        gradient_color="#050811",
        gradient_opacity=0.55,
        gradient_direction="bottom",
        contrast=1.05,
        saturation=1.05,
        prompt_suffix="clean documentary visual focal subject, balanced lighting, no embedded text",
    ),
}


def list_thumbnail_styles() -> list[dict[str, Any]]:
    return [
        {
            "style_id": p.style_id,
            "label": p.label,
            "description": p.description,
            "background_color": p.background_color,
            "accent_color": p.accent_color,
            "headline_color": p.headline_color,
            "subtitle_color": p.subtitle_color,
        }
        for p in STYLE_PRESETS.values()
    ]


def get_style_preset(style_id: str) -> ThumbnailStylePreset:
    return STYLE_PRESETS.get(style_id, STYLE_PRESETS[ThumbnailStyle.PROFESSIONAL_DOCUMENTARY.value])


def build_default_composition(
    *,
    style: str,
    headline: str,
    subtitle: str = "",
    width: int = 1280,
    height: int = 720,
    brand_accent_color: str | None = None,
) -> ThumbnailCompositionSpec:
    preset = get_style_preset(style)
    accent = (brand_accent_color or "").strip() or preset.accent_color
    headline_size = max(48, int(round(height * 0.115)))
    subtitle_size = max(28, int(round(height * 0.056)))

    layers = [
        ThumbnailTextLayer(
            layer_id="txt_headline",
            role="headline",
            text=headline.strip(),
            font_family="Sans",
            font_size=headline_size,
            font_color=preset.headline_color,
            bg_color=preset.background_color,
            box_enabled=False,
            x_norm=0.06,
            y_norm=0.60 if subtitle.strip() else 0.68,
            align="left",
            stroke_width=4,
            stroke_color="#000000",
            shadow_enabled=True,
        )
    ]
    if subtitle.strip():
        layers.append(
            ThumbnailTextLayer(
                layer_id="txt_subtitle",
                role="subtitle",
                text=subtitle.strip(),
                font_family="Sans",
                font_size=subtitle_size,
                font_color=accent,
                bg_color="#000000",
                box_enabled=False,
                x_norm=0.06,
                y_norm=0.80,
                align="left",
                stroke_width=2,
                stroke_color="#000000",
                shadow_enabled=True,
            )
        )

    return ThumbnailCompositionSpec(
        style=preset.style_id,
        background_color=preset.background_color,
        accent_color=accent,
        width=width,
        height=height,
        overlay=ThumbnailOverlayConfig(
            gradient_enabled=True,
            gradient_color=preset.gradient_color,
            gradient_opacity=preset.gradient_opacity,
            gradient_direction=preset.gradient_direction,
            vignette=True,
            contrast=preset.contrast,
            saturation=preset.saturation,
        ),
        text_layers=layers,
    )
