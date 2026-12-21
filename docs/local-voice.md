# Local voice on Windows

Whisper turns speech into text on your Windows computer. Audio stays local. Spoken tasks and changes go to
the selected agent just like typed instructions. Without a model, the bar falls back to the webview's speech
recognition, which may send your audio to Microsoft.

## How it works

While the bar listens, the app runs `python -m openskydive_bridge.dictation` with the bridge's own Python
(`src-tauri/src/voice/local.rs`). That process:

1. opens the default microphone (16 kHz mono, through `sounddevice`);
2. finds each sentence with the local speech detector (`speech_detect.FloorDetector`; a pause of 0.8 s ends one);
3. turns each sentence into text with Whisper, run by `sherpa-onnx` on the CPU;
4. drops what Whisper makes up from silence ("Terima kasih telah menonton", "Thank you") and sounds shorter than
   0.35 s, and hands each sentence to the bar.

With the mic on, Whisper keeps listening during a task. Say a change to steer the current task, or say
“stop”, “berhenti”, “stop dulu”, “batal” or “cancel” on its own to stop. The microphone turns off while an
approval is open. Use the controls to answer a question or resume a paused task.

Closing the bar, finishing the task or turning the mic off releases the microphone.

## Set it up

The Windows installer's runtime includes the `local-voice` extra. The Whisper model is a separate download.
If you run from source, install the extra into the bridge's environment:

```powershell
cd bridge
uv pip install --python .venv -e ".[local-voice]"
```

Download a Whisper model exported for sherpa-onnx (int8 files are enough) into `bridge\models\whisper`, or anywhere
else and name the folder in `OPENSKYDIVE_WHISPER_DIR`. The folder needs `*-encoder*.onnx`, `*-decoder*.onnx` and
`*-tokens.txt`:

| Model | Files (int8) | One 6 s sentence on a 12-thread laptop CPU | Indonesian |
|-------|--------------|--------------------------------------------|------------|
| [small](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-small) | 375 MB | about 4 s | good |
| [base](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base) | 160 MB | about 1.6 s | often wrong |

Downloading the model is the only network use; the app never fetches it on its own.

## Language

Whisper is told the language: `OPENSKYDIVE_DICTATION_LANGUAGE` (a Whisper code such as `id` or `en`) wins, else the
language of the system locale, else Indonesian.

## Check it without the microphone

```powershell
$env:OPENSKYDIVE_WHISPER_DIR = "D:\models\whisper-small"
.\.venv\Scripts\python -m openskydive_bridge.dictation --wav sentence.wav --locale id-ID
```

prints the text and how long loading and transcribing took. The WAV must be 16 kHz, mono, 16-bit.
