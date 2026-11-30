"""
Speech-to-text transcription of verbal-fluency recordings with WhisperX.

Each recording is named ``{PID}_{S#}_{block}_{n}_{ITEM}.wav`` (see core/trials.py). The
block and item tell us what the participant was asked to produce, so the decoder is
primed with an ``initial_prompt`` of example words:

- phonemic (e.g. ``..._phonemic_4_M.wav``): words that start with the letter M
- semantic / practice (e.g. ``..._ssemantic_2_ANIMAL.wav``): words from the ANIMAL category

The prompt only nudges Whisper toward the right spelling when audio is ambiguous; it
does not restrict output, so off-category or wrong-letter words are still transcribed.

WhisperX forced alignment then gives every word a start/end time in seconds with
millisecond precision, relative to the start of the .wav file.

Recordings are read from ``results/{PID}/audio/`` and one ``.txt`` per recording is
written to ``results/{PID}/transcriptions/``.

Can be run standalone (from ``src/``) to (re)transcribe a participant::

    python -m core.transcription US_Demo_01
    python -m core.transcription US_Demo_01 --overwrite
"""

from __future__ import annotations

import argparse
import ctypes
import dataclasses
import datetime
import importlib.util
import os
import re
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import utils.config as cfg
from utils.logger import get_logger
from utils.paths import audio_dir, filename_component, transcriptions_dir


logger = get_logger("./src/core/transcription")

WHISPER_SAMPLE_RATE = 16_000


def whisperx_available() -> bool:
    """
    True if WhisperX can be imported in this Python environment.

    Cheap on purpose: find_spec() looks the module up without importing it, so this
    never pays the cost of loading WhisperX / PyTorch. WhisperX needs torch >= 2.5.1
    and PyTorch publishes no macOS Intel (x86_64) build after 2.2.2, so on such a
    computer this returns False and the task keeps the recordings for later.
    """
    try:
        return importlib.util.find_spec("whisperx") is not None
    except (ImportError, ValueError):
        return False


# {PID}_S{session}_{block}_{position}_{ITEM}[_vNN].wav — PID may itself contain underscores,
# so everything is matched from the right.
_FILENAME_RE = re.compile(
    r"^(?P<pid>.+)_S(?P<session>\d+)_(?P<block>practice|semantic|phonemic)"
    r"_(?P<position>\d+)_(?P<item>[^_]+?)(?P<run>_v\d{2,})?\.wav$",
    re.IGNORECASE,
)


# ---------- Hint vocabularies ----------

# Example words per semantic category, keyed by language then category (upper case).
SEMANTIC_HINTS: dict[str, dict[str, list[str]]] = {
    "en": {
        "ANIMALS": [
            "cat", "dog", "horse", "cow", "pig", "sheep", "goat", "chicken", "duck",
            "lion", "tiger", "bear", "wolf", "fox", "deer", "rabbit", "mouse", "rat",
            "squirrel", "monkey", "gorilla", "chimpanzee", "elephant", "giraffe",
            "zebra", "hippopotamus", "rhinoceros", "kangaroo", "koala", "panda",
            "camel", "llama", "flamingo", "penguin", "eagle", "owl", "parrot",
            "pelican", "ostrich", "snake", "lizard", "alligator", "crocodile",
            "turtle", "frog", "shark", "whale", "dolphin", "octopus", "jellyfish",
            "salmon", "spider", "bee", "butterfly", "ant", "cheetah", "leopard",
            "hamster", "raccoon", "skunk", "moose", "buffalo", "otter", "seal",
        ],
        "FRUITS": [
            "apple", "banana", "orange", "grape", "strawberry", "blueberry",
            "raspberry", "blackberry", "cranberry", "cherry", "peach", "pear", "plum",
            "apricot", "mango", "pineapple", "papaya", "watermelon", "cantaloupe",
            "honeydew", "kiwi", "lemon", "lime", "grapefruit", "tangerine",
            "clementine", "coconut", "pomegranate", "fig", "date", "guava",
            "passion fruit", "dragon fruit", "lychee", "persimmon", "nectarine",
            "avocado", "tomato", "starfruit", "durian", "jackfruit", "kumquat",
        ],
        "FURNITURE": [
            "chair", "table", "desk", "sofa", "couch", "bed", "dresser", "nightstand",
            "bookshelf", "bookcase", "cabinet", "cupboard", "wardrobe", "armoire",
            "stool", "bench", "ottoman", "recliner", "futon", "crib", "bunk bed",
            "hutch", "credenza", "sideboard", "buffet", "vanity", "chest",
            "loveseat", "armchair", "rocking chair", "coffee table", "end table",
            "dining table", "filing cabinet", "lamp", "mirror", "headboard",
            "shelf", "chaise", "hammock", "highchair", "tv stand",
        ],
        "OCCUPATIONS": [
            "teacher", "doctor", "nurse", "lawyer", "engineer", "police officer",
            "firefighter", "chef", "cook", "waiter", "farmer", "dentist", "pharmacist",
            "scientist", "professor", "accountant", "architect", "artist", "actor",
            "musician", "writer", "journalist", "pilot", "driver", "mechanic",
            "electrician", "plumber", "carpenter", "painter", "barber", "hairdresser",
            "baker", "butcher", "cashier", "secretary", "manager", "judge", "soldier",
            "surgeon", "veterinarian", "psychologist", "librarian", "janitor",
            "programmer",
        ],
        "CLOTHING": [
            "shirt", "t-shirt", "blouse", "sweater", "hoodie", "jacket", "coat",
            "vest", "pants", "jeans", "shorts", "skirt", "dress", "suit", "tie",
            "socks", "shoes", "boots", "sneakers", "sandals", "slippers", "hat",
            "cap", "beanie", "scarf", "gloves", "mittens", "belt", "underwear",
            "bra", "pajamas", "robe", "leggings", "tank top", "overalls",
            "cardigan", "blazer", "tuxedo", "swimsuit", "bikini", "poncho",
            "raincoat", "sweatpants", "turtleneck", "uniform",
        ],
        "COUNTRY": [
            "United States", "Canada", "Mexico", "Brazil", "Argentina", "Chile",
            "Peru", "Colombia", "Venezuela", "Cuba", "England", "France", "Germany",
            "Italy", "Spain", "Portugal", "Ireland", "Netherlands", "Belgium",
            "Switzerland", "Austria", "Sweden", "Norway", "Denmark", "Finland",
            "Poland", "Greece", "Russia", "Ukraine", "Turkey", "Egypt", "Nigeria",
            "Kenya", "South Africa", "Morocco", "Ethiopia", "China", "Japan",
            "Korea", "India", "Pakistan", "Vietnam", "Thailand", "Philippines",
            "Indonesia", "Australia", "New Zealand", "Israel", "Iran", "Iraq",
        ],
    },
    "es": {
        "ANIMALS": [
            "gato", "perro", "caballo", "vaca", "cerdo", "oveja", "cabra", "gallina",
            "pato", "león", "tigre", "oso", "lobo", "zorro", "venado", "conejo",
            "ratón", "ardilla", "mono", "gorila", "elefante", "jirafa", "cebra",
            "hipopótamo", "rinoceronte", "canguro", "panda", "camello", "llama",
            "flamenco", "pingüino", "águila", "búho", "loro", "serpiente",
            "lagartija", "cocodrilo", "tortuga", "rana", "tiburón", "ballena",
            "delfín", "pulpo", "araña", "abeja", "mariposa", "hormiga",
        ],
        "FRUITS": [
            "manzana", "plátano", "naranja", "uva", "fresa", "arándano", "frambuesa",
            "cereza", "durazno", "pera", "ciruela", "mango", "piña", "papaya",
            "sandía", "melón", "kiwi", "limón", "lima", "toronja", "mandarina",
            "coco", "granada", "higo", "guayaba", "maracuyá", "pitaya", "aguacate",
            "tomate", "mamey", "tuna", "chabacano", "guanábana", "carambola",
        ],
        "FURNITURE": [
            "silla", "mesa", "escritorio", "sofá", "sillón", "cama", "cómoda",
            "buró", "librero", "estante", "repisa", "gabinete", "alacena", "armario",
            "ropero", "banco", "taburete", "banca", "litera", "cuna", "tocador",
            "vitrina", "aparador", "baúl", "mecedora", "lámpara", "espejo",
            "cabecera", "hamaca", "mesita", "perchero", "zapatero",
        ],
        "OCCUPATIONS": [
            "maestro", "doctor", "médico", "enfermera", "abogado", "ingeniero",
            "policía", "bombero", "cocinero", "mesero", "agricultor", "dentista",
            "farmacéutico", "científico", "profesor", "contador", "arquitecto",
            "artista", "actor", "músico", "escritor", "periodista", "piloto", "chofer",
            "mecánico", "electricista", "plomero", "carpintero", "pintor", "peluquero",
            "panadero", "carnicero", "cajero", "secretaria", "gerente", "juez",
            "soldado", "cirujano", "veterinario", "psicólogo", "bibliotecario",
            "conserje", "programador",
        ],
        "CLOTHING": [
            "camisa", "camiseta", "playera", "blusa", "suéter", "sudadera",
            "chaqueta", "chamarra", "abrigo", "chaleco", "pantalón", "pantalones",
            "jeans", "shorts", "falda", "vestido", "traje", "corbata", "calcetines",
            "zapatos", "botas", "tenis", "sandalias", "pantuflas", "sombrero",
            "gorra", "gorro", "bufanda", "guantes", "cinturón", "calzones", "sostén",
            "pijama", "bata", "mallas", "overol", "saco", "esmoquin", "traje de baño",
            "poncho", "impermeable", "uniforme",
        ],
        "COUNTRY": [
            "Estados Unidos", "Canadá", "México", "Guatemala", "Honduras",
            "El Salvador", "Nicaragua", "Costa Rica", "Panamá", "Cuba",
            "República Dominicana", "Puerto Rico", "Colombia", "Venezuela",
            "Ecuador", "Perú", "Bolivia", "Chile", "Argentina", "Uruguay",
            "Paraguay", "Brasil", "España", "Francia", "Alemania", "Italia",
            "Inglaterra", "Portugal", "Rusia", "China", "Japón", "Corea", "India",
            "Egipto", "Marruecos", "Sudáfrica", "Australia",
        ],
    },
}

# Example words per starting letter, keyed by language then letter (upper case).
PHONEMIC_HINTS: dict[str, dict[str, list[str]]] = {
    "en": {
        "F": [
            "fish", "fan", "farm", "fast", "father", "face", "fall", "family", "far",
            "fat", "feather", "feel", "fence", "field", "fight", "film", "find", "fine",
            "finger", "fire", "first", "five", "flag", "flame", "floor", "flower",
            "fly", "fog", "fold", "food", "foot", "forest", "fork", "form", "frame",
            "free", "friend", "frog", "front", "fruit", "full", "fun", "funny", "fur",
        ],
        "A": [
            "apple", "ant", "arm", "air", "airplane", "alarm", "album", "alive", "all",
            "allow", "almond", "almost", "alone", "along", "also", "always", "amazing",
            "amount", "anchor", "angel", "angry", "animal", "ankle", "answer", "apron",
            "arch", "area", "argue", "army", "around", "arrive", "arrow", "art",
            "artist", "ask", "asleep", "attic", "aunt", "autumn", "avocado", "awake",
            "away", "axe",
        ],
        "S": [
            "sun", "sand", "salt", "same", "sad", "safe", "sail", "salad", "sandwich",
            "sauce", "save", "say", "school", "sea", "seat", "second", "see", "seed",
            "sell", "send", "seven", "shadow", "shape", "sheep", "shelf", "shell",
            "ship", "shirt", "shoe", "shop", "short", "sing", "sister", "sit", "six",
            "sky", "sleep", "slow", "small", "smile", "snake", "snow", "soap", "sock",
        ],
        "C": [
            "cat", "car", "cake", "candle", "camera", "candy", "cap", "card",
            "carpet", "carrot", "castle", "cave", "cereal", "chair", "chalk",
            "cheese", "cherry", "chicken", "child", "church", "circle", "city",
            "class", "clock", "cloud", "coat", "coffee", "coin", "cold", "color",
            "computer", "cookie", "corn", "cotton", "couch", "cow", "crab", "cup",
            "curtain", "cycle", "cent", "celery", "cinnamon",
        ],
        "K": [
            "kangaroo", "karate", "kayak", "keep", "kettle", "key", "keyboard",
            "kick", "kid", "kidney", "kill", "kind", "king", "kingdom", "kiss",
            "kit", "kitchen", "kite", "kitten", "kiwi", "knee", "kneel", "knife",
            "knight", "knit", "knock", "knot", "know", "knowledge", "koala",
            "kernel", "ketchup", "kennel", "kelp", "keg", "kilogram", "kindle",
        ],
        "H": [
            "hair", "half", "hall", "ham", "hammer", "hand", "happy", "harbor",
            "hard", "harp", "hat", "hate", "have", "hawk", "head", "heal", "heart",
            "heat", "heavy", "helicopter", "hello", "helmet", "help", "hen", "herb",
            "hero", "hide", "high", "hill", "hippo", "history", "hold", "hole",
            "holiday", "home", "honey", "hook", "hope", "horse", "hospital", "hot",
            "hotel", "hour", "house", "hug", "human", "hungry", "hurt",
        ],
        "M": [
            "machine", "mad", "magazine", "magic", "magnet", "mail", "make", "man",
            "mango", "map", "marble", "march", "market", "mask", "match", "math",
            "meal", "meat", "medal", "medicine", "melon", "memory", "metal",
            "microwave", "milk", "mind", "mirror", "money", "monkey", "monster",
            "month", "moon", "morning", "mother", "motor", "mountain", "mouse",
            "mouth", "movie", "mud", "muffin", "muscle", "museum", "music",
            "mustard",
        ],
    },
    "es": {
        "F": [
            "faro", "falda", "familia", "fama", "farmacia", "fecha", "feliz", "feo",
            "feria", "fiebre", "fiel", "fiesta", "figura", "fila", "filo", "fin",
            "fino", "firma", "flaco", "flan", "flauta", "flecha", "flor", "foca",
            "foco", "fogata", "fondo", "forma", "foto", "frasco", "fresa", "fresco",
            "frijol", "frío", "fruta", "fuego", "fuente", "fuerte", "fumar", "fútbol",
        ],
        "A": [
            "agua", "abeja", "abrazo", "abrigo", "abrir", "abuelo", "aceite", "acero",
            "actor", "adentro", "adiós", "agosto", "águila", "aguja", "ahora", "aire",
            "ajo", "ala", "alegre", "alfombra", "algodón", "alma", "almohada", "alto",
            "amar", "amarillo", "amigo", "amor", "ancho", "anillo", "animal", "año",
            "árbol", "arco", "arena", "arroz", "arte", "asado", "avión", "ayer",
            "ayuda", "azul",
        ],
        "S": [
            "sal", "sábado", "sábana", "saber", "sabor", "saco", "sala", "salida",
            "salsa", "salud", "sandía", "sangre", "sano", "santo", "sapo", "sartén",
            "seco", "sed", "seda", "seguro", "seis", "selva", "semana", "semilla",
            "sentir", "señor", "serpiente", "siete", "silla", "sol", "sombra",
            "sombrero", "sonrisa", "sopa", "suave", "subir", "sucio", "suelo", "sueño",
            "suerte",
        ],
        "C": [
            "casa", "cama", "carro", "cabeza", "caballo", "café", "caja", "calle",
            "camino", "campo", "canción", "cara", "carne", "carta", "cebolla",
            "cielo", "cine", "ciudad", "cocina", "codo", "cola", "color", "comida",
            "corazón", "cuchara", "cuchillo", "cuerpo", "cuello", "cuento", "cuna",
        ],
        "K": [
            "kilo", "kilómetro", "kiwi", "koala", "karate", "kayak", "kétchup",
            "kiosco", "kínder", "kermés",
        ],
        "H": [
            "hacha", "hada", "hambre", "harina", "helado", "hermano", "hermana",
            "hielo", "hierro", "hija", "hijo", "hilo", "historia", "hoja", "hombre",
            "hombro", "hora", "horno", "hospital", "hotel", "hoy", "hueso", "huevo",
            "humo", "hormiga", "hongo", "huerto", "huella",
        ],
        "M": [
            "madre", "maestro", "maíz", "mamá", "mano", "manzana", "mañana", "mapa",
            "mar", "mariposa", "martes", "mesa", "miel", "minuto", "mochila",
            "mono", "montaña", "morado", "mosca", "muñeca", "mujer", "mundo",
            "música", "muelle", "melón", "mercado", "médico", "miedo",
        ],
    },
}

# Whisper truncates the prompt to ~224 tokens.
_MAX_PROMPT_WORDS = 40

# An output that is just this many (or more) consecutive prompt words, in prompt order,
# is treated as Whisper echoing the prompt rather than transcribing the audio.
_ECHO_MIN_WORDS = 3


# ---------- Filename parsing / prompt building ----------

@dataclass(frozen=True)
class RecordingInfo:
    path: Path
    pid: str
    session: int
    block: str        # practice / semantic / phonemic
    position: int
    item: str         # category (e.g. ANIMAL) or letter (e.g. M), upper case
    run: str = ""     # "" for a PID's first run, else "_v02", "_v03", ...

    @property
    def task_type(self) -> str:
        """Practice trials are semantic (see core/stimuli.py)."""
        return "phonemic" if self.block == "phonemic" else "semantic"


def parse_recording_name(path: Path) -> RecordingInfo | None:
    """Parse a recording filename; return None if it doesn't follow the task's naming."""
    match = _FILENAME_RE.match(path.name)
    if not match:
        return None
    return RecordingInfo(
        path=path,
        pid=match["pid"],
        session=int(match["session"]),
        block=match["block"].lower(),
        position=int(match["position"]),
        item=match["item"].upper(),
        run=match["run"] or "",
    )


def language_from_pid(pid: str) -> str | None:
    """Mirror core/saves.py: PIDs starting with U are English, M are Spanish."""
    first = pid[:1].upper()
    if first == "U":
        return "en"
    if first == "M":
        return "es"
    return None  # let Whisper detect it


def hint_words(info: RecordingInfo, language: str | None) -> list[str]:
    """Example words for the recording's category / letter."""
    lang = language if language in SEMANTIC_HINTS else "en"
    if info.task_type == "phonemic":
        words = PHONEMIC_HINTS[lang].get(info.item)
        if words is None:
            # Unknown letter: fall back to any hint word starting with that letter.
            pool = {w for cat in SEMANTIC_HINTS[lang].values() for w in cat}
            pool |= {w for letter in PHONEMIC_HINTS[lang].values() for w in letter}
            words = sorted(w for w in pool if w[:1].upper() == info.item[:1])
    else:
        words = SEMANTIC_HINTS[lang].get(info.item, [])
    return words[:_MAX_PROMPT_WORDS]


def build_prompt(info: RecordingInfo, language: str | None) -> str | None:
    """
    Build the Whisper initial_prompt that primes decoding toward the expected words.

    The prompt is only a comma-separated word list. Whisper treats the prompt as text
    that was already spoken, so an instruction sentence ("Naming fruits as fast as
    possible: ...") gets echoed back as the transcript when the audio start is unclear.
    """
    words = hint_words(info, language)
    return ", ".join(words) + "," if words else None


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", text.lower())


def looks_like_prompt_echo(text: str, prompt: str | None) -> bool:
    """True if ``text`` is just a run of consecutive prompt words in prompt order."""
    if not prompt:
        return False
    said = _normalize_words(text)
    if len(said) < _ECHO_MIN_WORDS:
        return False
    hinted = _normalize_words(prompt)
    n = len(said)
    return any(hinted[i:i + n] == said for i in range(len(hinted) - n + 1))


# ---------- Audio ----------

def load_wav_16k(path: Path) -> np.ndarray:
    """
    Read a PCM .wav and return mono float32 audio at 16 kHz in [-1, 1].

    Reading the file directly avoids WhisperX's ffmpeg dependency.
    """
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())

    if sample_width != 2:
        raise ValueError(f"{path.name}: expected 16-bit PCM, got {8 * sample_width}-bit.")

    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)

    if rate != WHISPER_SAMPLE_RATE and audio.size:
        try:
            import torch
            import torchaudio.functional as AF

            audio = AF.resample(torch.from_numpy(audio), rate, WHISPER_SAMPLE_RATE).numpy()
        except ImportError:
            duration = audio.size / rate
            target = np.arange(0, duration, 1 / WHISPER_SAMPLE_RATE)
            audio = np.interp(target, np.arange(audio.size) / rate, audio).astype(np.float32)

    return np.ascontiguousarray(audio, dtype=np.float32)


# ---------- WhisperX ----------

class Transcriber:
    """Holds the WhisperX ASR model and per-language alignment models."""

    def __init__(
        self,
        model_name: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        batch_size: int | None = None,
    ) -> None:
        _prefer_system_msvc_runtime()
        import whisperx  # heavy import; only needed when transcribing

        self._whisperx = whisperx
        self.device = device or cfg.WHISPER_DEVICE or _default_device()
        self.model_name = model_name or (
            cfg.WHISPER_MODEL_GPU if self.device == "cuda" else cfg.WHISPER_MODEL_CPU
        )
        self.compute_type = compute_type or ("float16" if self.device == "cuda" else "int8")
        self.batch_size = batch_size or cfg.WHISPER_BATCH_SIZE

        logger.info(
            "Loading WhisperX model '%s' on %s (%s)", self.model_name, self.device, self.compute_type
        )
        asr_options = {
            # Fluency responses are short isolated words; don't let earlier text bias
            # later windows, and don't drop low-confidence words.
            "condition_on_previous_text": False,
            "suppress_numerals": False,
        }
        kwargs = dict(device=self.device, compute_type=self.compute_type, asr_options=asr_options)
        try:
            # Silero VAD needs no Hugging Face token / pyannote download.
            self.model = whisperx.load_model(self.model_name, vad_method="silero", **kwargs)
        except TypeError:
            self.model = whisperx.load_model(self.model_name, **kwargs)
        self._base_options = self.model.options
        self._align_models: dict[str, tuple] = {}

    def _set_prompt(self, prompt: str | None) -> None:
        opts = self._base_options
        if dataclasses.is_dataclass(opts):
            self.model.options = dataclasses.replace(opts, initial_prompt=prompt)
        else:  # older faster-whisper: NamedTuple
            self.model.options = opts._replace(initial_prompt=prompt)

    def _align_model(self, language: str):
        if language not in self._align_models:
            logger.info("Loading WhisperX alignment model for '%s'", language)
            self._align_models[language] = self._whisperx.load_align_model(
                language_code=language, device=self.device
            )
        return self._align_models[language]

    def transcribe(self, info: RecordingInfo, language: str | None) -> dict:
        audio = load_wav_16k(info.path)
        prompt = build_prompt(info, language)
        self._set_prompt(prompt)

        result = self.model.transcribe(audio, batch_size=self.batch_size, language=language)
        text = " ".join(seg.get("text", "") for seg in result.get("segments", []))

        echo_retry = False
        if looks_like_prompt_echo(text, prompt):
            logger.warning(
                "%s: output repeats the hint prompt (%r); re-transcribing without it",
                info.path.name, text.strip(),
            )
            echo_retry = True
            self._set_prompt(None)
            result = self.model.transcribe(audio, batch_size=self.batch_size, language=language)

        detected = result.get("language") or language or "en"
        segments = result.get("segments", [])

        if segments:
            try:
                align_model, metadata = self._align_model(detected)
                aligned = self._whisperx.align(
                    segments, align_model, metadata, audio, self.device,
                    return_char_alignments=False,
                )
                segments = aligned.get("segments", segments)
            except Exception as error:  # alignment model missing for language, etc.
                logger.warning("Word alignment failed for %s: %s", info.path.name, error)

        return {
            "language": detected,
            "prompt": prompt,
            "echo_retry": echo_retry,
            "duration": audio.size / WHISPER_SAMPLE_RATE,
            "segments": segments,
        }


def _prefer_system_msvc_runtime() -> None:
    """
    Load Windows' own (current) msvcp140.dll before WhisperX's native libraries.

    When the venv is built from an Anaconda Python, Anaconda's older msvcp140.dll
    (14.29) gets picked up first, and recent ctranslate2 / onnxruntime builds crash
    with an access violation (segfault) against it. Loading the newer system copy
    first makes Windows reuse it for every later load of that DLL name.
    """
    if sys.platform != "win32":
        return
    system_dll = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "msvcp140.dll"
    if system_dll.exists():
        try:
            ctypes.WinDLL(str(system_dll))
        except OSError as error:
            logger.warning("Could not preload %s: %s", system_dll, error)


def _default_device() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


# ---------- Output ----------

def _ts(seconds: float | None) -> str:
    """Seconds with millisecond precision, e.g. 12.345."""
    return "NA" if seconds is None else f"{seconds:.3f}"


def _clock(seconds: float | None) -> str:
    """mm:ss.mmm"""
    if seconds is None:
        return "NA"
    minutes, secs = divmod(seconds, 60)
    return f"{int(minutes):02d}:{secs:06.3f}"


def format_transcript(info: RecordingInfo, result: dict, transcriber: Transcriber) -> str:
    segments = result["segments"]
    lines = [
        f"file: {info.path.name}",
        f"participant_id: {info.pid}",
        f"session: S{info.session}",
        f"block: {info.block}",
        f"position_in_block: {info.position}",
        f"{'letter' if info.task_type == 'phonemic' else 'category'}: {info.item}",
        f"language: {result['language']}",
        f"audio_duration_s: {_ts(result['duration'])}",
        f"model: whisperx {transcriber.model_name} ({transcriber.device}, {transcriber.compute_type})",
        f"prompt: {result['prompt'] or ''}",
        "prompt_echo_retry: "
        + ("yes (first pass repeated the prompt; this transcript was made without it)"
           if result.get("echo_retry") else "no"),
        f"transcribed_at: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "# Times are seconds from the start of the recording (millisecond precision).",
        "# Words with start/end NA could not be time-aligned (e.g. digits).",
        "",
        "## Full text",
        " ".join(seg.get("text", "").strip() for seg in segments).strip() or "(no speech detected)",
        "",
        "## Words",
        "index\tstart_s\tend_s\tstart\tend\tscore\tword",
    ]

    index = 0
    for seg in segments:
        words = seg.get("words")
        if not words:  # alignment unavailable: fall back to segment-level timing
            words = [{"word": seg.get("text", "").strip(), "start": seg.get("start"),
                      "end": seg.get("end")}]
        for word in words:
            # Drop Whisper's list punctuation ("hyena," -> "hyena"); keep inner hyphens etc.
            text = str(word.get("word", "")).strip().strip(".,!?;:\"“”¿¡()")
            if not text:
                continue
            index += 1
            start, end = word.get("start"), word.get("end")
            score = word.get("score")
            lines.append(
                f"{index}\t{_ts(start)}\t{_ts(end)}\t{_clock(start)}\t{_clock(end)}\t"
                f"{'NA' if score is None else f'{score:.3f}'}\t{text}"
            )

    lines += ["", "## Segments", "start_s\tend_s\ttext"]
    for seg in segments:
        lines.append(f"{_ts(seg.get('start'))}\t{_ts(seg.get('end'))}\t{seg.get('text', '').strip()}")

    return "\n".join(lines) + "\n"


# ---------- Entry points ----------

def find_recordings(pid: str) -> list[RecordingInfo]:
    """
    All task recordings in results/{pid}/audio/ that belong to exactly this run.

    ``pid`` is the run folder name: the PID, or e.g. {PID}_v02 for a repeated run.
    """
    recordings = []
    file_pid = filename_component(pid)  # trials.py sanitizes the PID the same way
    for path in sorted(audio_dir(pid).glob("*.wav")):
        info = parse_recording_name(path)
        if info is not None and filename_component(info.pid + info.run) == file_pid:
            recordings.append(info)
    order = {"practice": 0, "semantic": 1, "phonemic": 2}
    return sorted(recordings, key=lambda r: (r.session, order[r.block], r.position))


def transcribe_participant(
    pid: str,
    *,
    overwrite: bool = False,
    transcriber: Transcriber | None = None,
) -> list[Path]:
    """
    Transcribe every .wav for ``pid`` into results/{PID}/transcriptions/<wav name>.txt.

    Recordings that already have a transcript are skipped unless ``overwrite`` is True
    (so a participant's later sessions don't re-transcribe earlier ones).

    :return: Paths of the transcripts written
    """
    recordings = find_recordings(pid)
    if not recordings:
        logger.warning("No recordings found for PID %s in %s", pid, audio_dir(pid))
        return []

    out_dir = transcriptions_dir(pid)
    out_dir.mkdir(parents=True, exist_ok=True)
    todo = [
        r for r in recordings
        if overwrite or not (out_dir / f"{r.path.stem}.txt").exists()
    ]
    if not todo:
        logger.info("All %d recordings for %s are already transcribed", len(recordings), pid)
        return []

    language = language_from_pid(pid)
    transcriber = transcriber or Transcriber()
    written: list[Path] = []

    for n, info in enumerate(todo, start=1):
        out_path = out_dir / f"{info.path.stem}.txt"
        logger.info("Transcribing %d/%d: %s", n, len(todo), info.path.name)
        try:
            result = transcriber.transcribe(info, language)
        except Exception:
            logger.exception("Transcription failed for %s", info.path.name)
            continue
        out_path.write_text(format_transcript(info, result, transcriber), encoding="utf-8")
        written.append(out_path)
        logger.info("Transcript saved: %s", out_path)

    logger.info("Transcribed %d/%d recordings for %s", len(written), len(todo), pid)
    return written


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Transcribe verbal-fluency recordings with WhisperX.")
    parser.add_argument("pid", help="Results folder name, e.g. US_Demo_01 or US_Demo_01_v02")
    parser.add_argument("--overwrite", action="store_true", help="Redo existing transcripts")
    parser.add_argument("--model", help="Whisper model name (default from utils/config.py)")
    parser.add_argument("--device", choices=["cpu", "cuda"], help="Force CPU or GPU")
    args = parser.parse_args(argv)

    transcriber = Transcriber(model_name=args.model, device=args.device)
    transcribe_participant(args.pid, overwrite=args.overwrite, transcriber=transcriber)


if __name__ == "__main__":
    main()
