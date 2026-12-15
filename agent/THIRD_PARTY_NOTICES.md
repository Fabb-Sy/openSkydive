# Third-party notices

## GUI-Actor (Microsoft)

Two files hold code written after GUI-Actor (https://github.com/microsoft/GUI-Actor), files
`src/gui_actor/modeling.py` and `src/gui_actor/inference.py`:

- `openskydive/engines/loop_candidates.py`: the pointer head (`VisionHeadMultiPatch`), the
  region-to-point rule and the system prompt.
- `openskydive/engines/gui_actor_mlx.py`: the same pointer head ported to MLX (`PointerHead`).

GUI-Actor is under the MIT License. Its `LICENSE` file, as of commit 23f2721:

```
MIT License

Copyright (c) 2025 Microsoft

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

## Model weights

The click model's weights are downloaded when first used and are not part of this repository:
`microsoft/GUI-Actor-2B-Qwen2-VL` (MIT), built on `Qwen/Qwen2-VL-2B-Instruct` (Apache-2.0).
