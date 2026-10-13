# 动作数据集

## exercise_db.json

来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)（The Unlicense，公共领域），
包含 870+ 个动作的英文说明和真人示意图（每个动作两张：起始姿势、结束姿势）。

用 `python3 tools/update_exercise_db.py` 更新。图片不放在仓库里，服务器第一次用到时从 GitHub 下载并缓存。

## exercises_dataset.json

来自 [exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset) 的文字数据（1300+ 个动作的名称、器材、
目标肌群、协同肌群和英文分步说明），用作 AI 写动作指导时的参考资料和肌群分类。

用 `python3 tools/update_exercises_dataset.py` 更新。

**只用了文字部分**。原仓库的图片和动图版权归 [Gym visual](https://gymvisual.com/)，不在 MIT 许可范围内，
这里没有下载也没有使用；要用动图需要自己向 Gym visual 购买授权（商品编号是这里的 `id` 后面加 `13`，例如 `0025` → `002513`）。

文字部分的许可：

```
MIT License

Copyright (c) 2026 Hasan Emir Yıldırım

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation and data files (the "Software"),
to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
sell copies of the Software, and to permit persons to whom the Software is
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
