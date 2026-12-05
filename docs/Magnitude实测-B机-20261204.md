# Magnitude vs ollama 同权重实测（B 机 JY）

时间：2026-12-04 23:31
机器：B = 192.168.1.107（JY），AMD Radeon RX 9070 XT 级显卡 + 63G 内存（WSL 侧不可见，Windows 原生）
模型：同一份权重 ornith-1.5:9b（Q4_K_M，6.55 GB），prompt 相同（英文 150 词产品介绍），max 200 tokens，temperature 0

## 结果
- Magnitude：88.7 / 89.0 / 89.1 tok/s，平均 **89.0 tok/s**，单次 2.25 s
- ollama：17.9 / 18.0 / 17.6 tok/s，平均 **17.8 tok/s**，单次 11.2–31.6 s（首跑含加载）
- 倍率：**约 5.0 倍**

## 环境核查（避免误判）
- `ollama ps`：size_vram=14387MB / size=18738MB → 约 77% 在显存，4.3G 溢出到内存
- `ollama --version`：0.40.16
- Magnitude 0.3.17，Runtime Ready，127.0.0.1:10100，Active model = ornith-1.5-9b

## 解读与限定
1. 同权重、同机、同参数，差异来自引擎调度，不是模型差异。
2. ollama 有 ~4.3G 溢出到内存（CPU+GPU 混合），这是它的保守装填；Magnitude 全量进显存，因此领先。
   若把 ollama 显存装填调满，差距会缩小，但不会消失（llama.cpp 后端 vs 自研调度）。
3. 单机单模型样本，未测并发、未测长上下文、未测连续跑 1 小时的热降频。
4. A 机（3070 8G）同款对比 3 次全 FAIL：模型未加载成功，原因是 8G 显存 + 该引擎装填策略；A 上不要再试。

## 结论
- 视频里「Magnitude 比 llama.cpp/ollama 快 2 倍」在 B 机上被实测成 **5 倍**（同权重）。
- 但 Magnitude 0.3.17 有明显工程门槛：首次启动要下 160M 运行时底座（十几分钟）、Windows 上必须有完整安装布局、脚本化调用要靠本地 HTTP。
- 建议：B 机作为本地推理主力就用它（ollama 模型可被它直接接管，不用重复下权重）；A 机不装。

## 扩测（2026-12-04 23:40）——结论修正

| 模型 | Magnitude | ollama | 说明 |
|---|---|---|---|
| ornith-1.5:9b（200 tok） | 89.0 tok/s | 17.8 tok/s | ollama 有 4.3G 溢出到内存 |
| medgemma2（200 tok） | 98.0 tok/s（首载 111s） | 89.1 tok/s | 两者都全显存时只差约 10% |
| mimo-v2.6（200 tok） | 409 冲突 ×2（失败） | 20.6 tok/s | Magnitude 未能加载该模型 |
| ornith-1.5:9b（800 tok 长输出） | 409 冲突（失败） | 16.6 tok/s | 长输出未验证成功 |

**修正后的判断（覆盖上文「5 倍」结论）**
1. 「5 倍」是 **ollama 溢出内存**造成的假象，不是引擎差距。把两者都放到全显存（medgemma2 那组），差距只有 **约 10%**。
2. Magnitude 0.3.17 稳定性不足：模型加载 111 秒、切换模型报 **409 冲突**、长输出直接失败。
3. 结论：**不把 Magnitude 作为生产默认引擎**。B 机保留 ollama 为默认本地推理；Magnitude 留作实验/单模型长驻场景。
4. 真正的性能教训不在引擎，在**装填**：ollama 把 4.3G 溢出到内存导致腰斩到 18 tok/s。要提速度，先调 ollama 的 gpu layers，而不是换引擎。
