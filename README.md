# Hand Serial Data Parsing

这个仓库用于把两种来源的手套数据读成统一结构:

- 串口工具导出的原始 `txt` 十六进制数据流
- 官方软件导出的 `csv` 表格

目前已经完成:

- 按协议切分 `txt` 中的左右手数据帧
- 从 `csv` 中还原 `256` 个传感器原始值
- 统一计算压力统计量
- 按 PDF 第 `7/8` 页把左手已文档化点位映射回五指和手掌区域

主脚本: `parse_hand_data.py`

## 环境

你本地已经创建了 conda 环境 `parse_hand_data`，推荐直接这样运行:

```bash
source /home/fmc3/miniforge3/etc/profile.d/conda.sh
conda activate parse_hand_data
```

脚本只依赖 Python 标准库，不需要额外安装第三方包。

## 协议来源

当前解析逻辑基于你提供的协议文档:

- PDF 第 `14/15` 页: 通信协议
- PDF 第 `7/8` 页: 左手传感器位置和区域编号
- PNG: 左手区域编号辅助图

## 通信协议

### 一帧如何开始

每个数据包都以固定帧头开始:

```text
AA 55 03 99
```

脚本会在 `txt` 数据流中扫描这个固定头，并把它当作每个包的起点。

### 包字段顺序

根据协议页，一包数据结构可以理解为:

```text
[AA 55 03 99] [Packet Sequence] [Sensor Type] [Data]
```

字段说明:

- `AA 55 03 99`: 固定帧头
- `Packet Sequence`:
  - `01`: 第一包
  - `02`: 第二包
- `Sensor Type`:
  - `01`: 左手 `LH`
  - `02`: 右手 `RH`
  - `03`: 左脚 `LF`
  - `04`: 右脚 `RF`
  - `05`: 全身 `WB`

在 Python 里:

- `frame[0:4]` 是帧头
- `frame[4]` 是 `Packet Sequence`
- `frame[5]` 是 `Sensor Type`

### 一帧左手数据如何拼接

一帧左手原始数据由两包组成:

```text
AA 55 03 99 | 01 | 01 | 128 bytes sensor data
AA 55 03 99 | 02 | 01 | 128 bytes sensor data | 16 bytes IMU
```

拼接规则:

- 第一包贡献前 `128` 个传感器值
- 第二包贡献后 `128` 个传感器值
- 第二包末尾额外有 `16` 字节 IMU

最终一帧得到:

- `256` 个传感器原始值
- `4` 个 `float32` IMU 数值，按 `little-endian` 解码

## CSV 解析逻辑

官方导出表里已经给出了聚合结果和原始数组:

- `HL_data` / `HR_data`: 长度为 `256` 的传感器数组
- `HL_pressure` / `HR_pressure`
- `HL_area` / `HR_area`
- `HL_max` / `HR_max`
- `HL_min` / `HR_min`
- `HL_avg` / `HR_avg`

脚本读取 `HL_data` 或 `HR_data` 后，会重新计算这些统计值，用来验证解析是否正确:

- `pressure = sum(values)`
- `area = count(values > 0)`
- `max = max(nonzero values)`
- `min = min(nonzero values)`
- `avg = pressure / area`

样例验证:

- 第一条左手 `csv` 数据重算结果为 `652 / 76 / 26 / 1 / 8.58`
- 与官方 CSV 中的 `HL_pressure / HL_area / HL_max / HL_min / HL_avg` 一致

## TXT 解析逻辑

`txt` 是连续十六进制字节流，脚本的处理顺序是:

1. 用正则提取所有两位十六进制字节
2. 扫描所有 `AA 55 03 99` 作为候选包头
3. 查找相邻的两包:
   - 第一包长度必须是 `134` 字节: `4` 字节帧头 + `1` 字节包序号 + `1` 字节传感器类型 + `128` 字节数据
   - 第二包长度必须是 `150` 字节: `4` 字节帧头 + `1` 字节包序号 + `1` 字节传感器类型 + `128` 字节数据 + `16` 字节 IMU
4. 要求第一包 `Packet Sequence = 01`
5. 要求第二包 `Packet Sequence = 02`
6. 要求两包的 `Sensor Type` 一致
7. 拼接两包中的 `128 + 128` 字节传感器数据
8. 把第二包最后 `16` 字节解成 `4` 个 `float32`

这份 `左手.txt` 样例目前可解析出 `44` 帧左手数据。

样例观察:

- `256` 个传感器压力值几乎全为 `0`
- IMU 区域是非零的，所以这份样例更像是“压力接近空载，但姿态数据正常”的抓包

## 左手 256 点映射

### 已完成的映射范围

根据 PDF 第 `7/8` 页，脚本已经内置以下左手区域编号:

- 小拇指压力区
- 无名指压力区
- 中指压力区
- 食指压力区
- 拇指压力区
- 小拇指弯折
- 无名指弯折
- 中指弯折
- 食指弯折
- 拇指弯折
- 手掌

这些布局定义在 `parse_hand_data.py` 里的 `LEFT_HAND_LAYOUTS`。

### 为什么不是完整 256 点

第 `7/8` 页并没有把完整 `256` 个索引全部解释出来，只明确给出了左手 `137` 个文档化位置。

因此脚本做了两层输出:

- `documented_nonzero_points`: 已在文档中明确出现，并且当前值非零的点
- `undocumented_nonzero_points`: 当前值非零，但文档第 `7/8` 页没有给出区域归属的点

这样做是为了避免把未知索引强行映射到错误位置。

## 命令示例

读取官方左手 `csv`:

```bash
python parse_hand_data.py export_grip_L_1772540519973_grip_R_1772540539373_2026-03-03T.csv --hand L --limit 2
```

读取串口 `txt`:

```bash
python parse_hand_data.py 左手.txt --limit 2
```

输出完整 `256` 点:

```bash
python parse_hand_data.py 左手.txt --limit 1 --full-values
```

输出左手区域映射:

```bash
python parse_hand_data.py export_grip_L_1772540519973_grip_R_1772540539373_2026-03-03T.csv --hand L --limit 1 --map-left-hand
```

## 输出结构

每条样本统一输出为一个 JSON 对象，核心字段包括:

- `source`: `txt` 或 `csv`
- `frame_index`: 样本序号
- `sensor_type_id`: 协议中的传感器类型编号
- `sensor_type_name`: 如 `LH`
- `hand`: `L` 或 `R`
- `values`: `256` 个原始点位值
- `metrics`: 重算后的统计值
- `imu_floats`: 仅 `txt` 第二包存在
- `imu_raw_hex`: 仅 `txt` 第二包存在
- `left_hand_map`: 开启 `--map-left-hand` 后输出

`left_hand_map` 里又包含:

- `regions`: 每个手指和手掌区域的索引布局、取值矩阵、区域统计值
- `documented_sensor_count`: 当前文档化点位总数
- `documented_nonzero_points`: 文档已定义且当前非零的点
- `undocumented_nonzero_points`: 文档未定义但当前非零的点

## 当前文件说明

- `parse_hand_data.py`: 解析主脚本
- `README.md`: 使用方法和协议说明
- `左手.txt`: 串口工具导出的样例流
- `export_grip_...csv`: 官方软件导出的样例表
- `矩侨工业--标品通信协议_20260311133935.pdf`: 协议文档
- `微信图片_2026-03-11_142140_869.png`: 左手区域示意图
