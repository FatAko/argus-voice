# Listening samples

Whole replies as the plugin speaks them in a conversation: through the engine's real speech output (sentence
splitter, normalization, cached short phrases, its pauses between sentences), recorded instead of played, with the
butler voice. Made with `bench/conversation_samples.py`; the texts are in that file.

| File | What it shows |
|---|---|
| `german/01_greeting.wav`, `english/01_greeting.wav` | the greeting and a short question |
| `*/02_tests.wav` | numbers in a short report |
| `*/03_explanation.wav` | three sentences of explanation |
| `*/04_numbers.wav` | port, decimal number, percentages and amounts spelled out |
| `*/05_date.wav` | a date, a time and a version number |
| `*/06_question.wav` | a question back, with a file name made speakable |
| `*/07_empathy.wav` | a calm, empathetic reply |
| `*/08_markdown.wav` | markdown, a list and a code block in the text: none of it is read out |

The voice is synthetic (see the main README); the samples are part of this project and MIT-licensed.
