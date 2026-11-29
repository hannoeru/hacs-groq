"""Speech-to-text support for Groq AI."""

from __future__ import annotations

import struct
from collections.abc import AsyncIterable

from homeassistant.components import stt
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from groq import AsyncGroq

from .const import (
    CONF_STT_MODEL,
    DOMAIN,
    LOGGER,
    RECOMMENDED_STT_MODEL,
)


def _create_wav_header(
    sample_rate: int, channels: int, bit_depth: int, data_size: int
) -> bytes:
    """Create a WAV file header for raw PCM data."""
    # WAV header structure (44 bytes)
    # RIFF header
    riff = b"RIFF"
    file_size = data_size + 36  # Total file size - 8
    wave = b"WAVE"
    # fmt chunk
    fmt = b"fmt "
    fmt_chunk_size = 16
    audio_format = 1  # PCM
    byte_rate = sample_rate * channels * (bit_depth // 8)
    block_align = channels * (bit_depth // 8)
    bits_per_sample = bit_depth
    # data chunk
    data = b"data"

    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        riff,
        file_size,
        wave,
        fmt,
        fmt_chunk_size,
        audio_format,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        data,
        data_size,
    )


def _wrap_audio_in_wav(audio_data: bytes, metadata: stt.SpeechMetadata) -> bytes:
    """Wrap raw PCM audio data in a WAV container."""
    # Map AudioBitRates to bit depth
    bit_depth_map = {
        stt.AudioBitRates.BITRATE_8: 8,
        stt.AudioBitRates.BITRATE_16: 16,
        stt.AudioBitRates.BITRATE_24: 24,
        stt.AudioBitRates.BITRATE_32: 32,
    }
    bit_depth = bit_depth_map.get(metadata.bit_rate, 16)

    # Map AudioChannels to channel count
    channels_map = {
        stt.AudioChannels.CHANNEL_MONO: 1,
        stt.AudioChannels.CHANNEL_STEREO: 2,
    }
    channels = channels_map.get(metadata.channel, 1)

    sample_rate = metadata.sample_rate

    wav_header = _create_wav_header(sample_rate, channels, bit_depth, len(audio_data))
    return wav_header + audio_data


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Groq STT entities."""
    for subentry in config_entry.subentries.values():
        if subentry.subentry_type != "stt":
            continue

        async_add_entities(
            [GroqSTTEntity(config_entry, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class GroqSTTEntity(stt.SpeechToTextEntity):
    """Groq speech-to-text entity."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the STT entity."""
        self.entry = entry
        self.subentry = subentry
        self._attr_unique_id = subentry.subentry_id
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="Groq",
            model=subentry.data.get(CONF_STT_MODEL, RECOMMENDED_STT_MODEL),
            entry_type=dr.DeviceEntryType.SERVICE,
        )

    @property
    def client(self) -> AsyncGroq:
        """Return the Groq client."""
        return self.entry.runtime_data

    @property
    def supported_languages(self) -> list[str]:
        """Return a list of supported languages."""
        # Whisper supports multilingual transcription
        return [
            "af",
            "ar",
            "hy",
            "az",
            "be",
            "bs",
            "bg",
            "ca",
            "zh",
            "hr",
            "cs",
            "da",
            "nl",
            "en",
            "et",
            "fi",
            "fr",
            "gl",
            "de",
            "el",
            "he",
            "hi",
            "hu",
            "is",
            "id",
            "it",
            "ja",
            "kn",
            "kk",
            "ko",
            "lv",
            "lt",
            "mk",
            "ms",
            "mr",
            "mi",
            "ne",
            "no",
            "fa",
            "pl",
            "pt",
            "ro",
            "ru",
            "sr",
            "sk",
            "sl",
            "es",
            "sw",
            "sv",
            "tl",
            "ta",
            "th",
            "tr",
            "uk",
            "ur",
            "vi",
            "cy",
        ]

    @property
    def supported_formats(self) -> list[stt.AudioFormats]:
        """Return a list of supported formats."""
        return [
            stt.AudioFormats.WAV,
            stt.AudioFormats.OGG,
        ]

    @property
    def supported_codecs(self) -> list[stt.AudioCodecs]:
        """Return a list of supported codecs."""
        return [
            stt.AudioCodecs.PCM,
            stt.AudioCodecs.OPUS,
        ]

    @property
    def supported_bit_rates(self) -> list[stt.AudioBitRates]:
        """Return a list of supported bit rates."""
        return [stt.AudioBitRates.BITRATE_16]

    @property
    def supported_sample_rates(self) -> list[stt.AudioSampleRates]:
        """Return a list of supported sample rates."""
        return [
            stt.AudioSampleRates.SAMPLERATE_16000,
            stt.AudioSampleRates.SAMPLERATE_44100,
            stt.AudioSampleRates.SAMPLERATE_48000,
        ]

    @property
    def supported_channels(self) -> list[stt.AudioChannels]:
        """Return a list of supported channels."""
        return [
            stt.AudioChannels.CHANNEL_MONO,
            stt.AudioChannels.CHANNEL_STEREO,
        ]

    async def async_process_audio_stream(
        self, metadata: stt.SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> stt.SpeechResult:
        """Process an audio stream to STT service."""
        # Collect all audio data
        audio_data = b""
        async for chunk in stream:
            audio_data += chunk

        if not audio_data:
            LOGGER.warning("Received empty audio stream")
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)

        # Get model from subentry data
        options = self.subentry.data
        model = options.get(CONF_STT_MODEL, RECOMMENDED_STT_MODEL)

        # Wrap raw PCM audio in WAV container for Groq API
        wav_data = _wrap_audio_in_wav(audio_data, metadata)
        file_name = "audio.wav"

        try:
            # Create transcription using Groq's Whisper API
            transcription = await self.client.audio.transcriptions.create(
                model=model,
                file=(file_name, wav_data),
                response_format="text",
                language=metadata.language if metadata.language != "*" else None,
            )

            if transcription:
                return stt.SpeechResult(
                    transcription,
                    stt.SpeechResultState.SUCCESS,
                )
            else:
                LOGGER.warning("Empty transcription result from Groq")
                return stt.SpeechResult(None, stt.SpeechResultState.ERROR)

        except Exception as err:
            LOGGER.error("Error during STT processing: %s", err)
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
