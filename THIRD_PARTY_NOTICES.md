# Third-party notices

argus-voice itself is licensed under the MIT License (see [LICENSE](LICENSE)). This file lists the
third-party material that is **distributed in this repository**, with the notices its licenses require, and the
models the setup downloads.

## Bundled model files

### Silero VAD — `engine/models/silero_vad.onnx`

Voice activity detector by the Silero Team, <https://github.com/snakers4/silero-vad>, used unchanged.

```
MIT License

Copyright (c) 2020-present Silero Team

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Smart Turn v3.2 — `engine/models/smart-turn-v3.2-cpu.onnx`

End-of-turn model by Daily (Pipecat), <https://github.com/pipecat-ai/smart-turn>, file
`smart-turn-v3.2-cpu.onnx` from <https://huggingface.co/pipecat-ai/smart-turn-v3>, used unchanged.

```
BSD 2-Clause License

Copyright (c) 2024–2025, Daily

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### The butler voice — `engine/models/butler.wav`

A 7-second voice prompt that gives the speech synthesizer its timbre. It is **synthetic**: it was
generated with Qwen3-TTS VoiceDesign (`Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign`, Apache-2.0), which
designs a voice from a written description, here of a calm, deep and polite butler. It is not a
recording of a real person and does not imitate one. The file is part of this project and is
distributed under its MIT License.

## Models downloaded at setup

Not part of this repository: `/argus-voice setup` downloads them from Hugging Face into the local cache.

- **Parakeet TDT 0.6B v3** by NVIDIA (<https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3>), in the MLX
  conversion `mlx-community/parakeet-tdt-0.6b-v3`. Licensed under CC-BY-4.0
  (<https://creativecommons.org/licenses/by/4.0/>); used unchanged for speech recognition.
- **Qwen3-TTS 0.6B Base** by the Qwen team, Alibaba (<https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base>), in the
  4-bit MLX conversion `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit`. Licensed under Apache-2.0.

The Python libraries are installed by `uv` from the lock file `engine/uv.lock`, each under its own license (see the
README).

## Measurement data

### Thorsten-Voice recordings — `bench/corpus/thorsten-de/`

40 sentences spoken by Thorsten Müller, from the Thorsten-Voice dataset `TV-44kHz-Full`, subset
`TV-2021.02-Neutral` (<https://huggingface.co/datasets/Thorsten-Voice/TV-44kHz-Full>), released under
CC0 1.0 (public domain dedication). Resampled to 24 kHz and trimmed; used only by the accent measure
in `bench/`. Thanks to Thorsten Müller for making his voice freely available.

## Vendored code

### SpeechMOS (UTMOS22 port) — `bench/thirdparty/speechmos/`

Used only by the measurement tools under `bench/`, not by the plugin. Reimplementation of the
UTMOS22 strong learner by tarepan, <https://github.com/tarepan/SpeechMOS>. Its license is
reproduced in full in [bench/thirdparty/speechmos/LICENSE](bench/thirdparty/speechmos/LICENSE)
(MIT, Copyright (c) 2023 tarepan).
