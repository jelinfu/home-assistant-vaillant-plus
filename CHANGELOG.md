# Changelog

## v2.1.0-local.3 (2026-12-29)
* **补全威能锅炉 S 码中文状态映射**：在 `utils.py` 的 `BURN_STATUS_MAP` 中补齐生活热水过渡态（`S.11` 风机启动、`S.12` 水泵运行、`S.15` 风机/水泵后运行、`S.16` 风机后吹扫）、水箱加热全阶段（`S.21–S.23`、`S.25–S.28`）以及常见保护/自检态（`S.53`、`S.54`、`S.98`），消除实机偶发 `状态码 S.11 / S.12 / S.15` 未翻译显示。

## v2.1.0-local.2 (2026-12-07)
* **消除 HA 2027.11 弃用警告**：`VaillantClimate` 与 `VaillantWaterHeater` 迁移至 `native_temperature_unit`、`native_current_temperature` 与 `native_target_temperature`。
* **修复新增锅炉二元传感器中文显示名**：移除 `VaillantBurnDerivedBinarySensor` 中的硬编码 `_attr_name`，使 `采暖燃烧中`、`生活热水燃烧中`、`防频繁启停锁定 (S.8)` 正确使用简体中文翻译。
* **显式声明实验性实体默认禁用属性**：在 `number.py` 与 `switch.py` 中显式传递 `_attr_entity_registry_enabled_default`。

## v2.1.0-local.1 (2026-12-07)
基于 `daxingplay/home-assistant-vaillant-plus` (`v2.0.0`) 与 `vaillant-plus-cn-api` (`v2.2.0`) 进行本地化复刻与底层可靠性重构：

### 底层协议层内嵌与缺陷修复 (`api/`)
* **彻底自包含**：内嵌 `vaillant-plus-cn-api` 协议代码至 `custom_components/vaillant_plus/api/`，移除外部 PyPI 依赖，独立可控。
* **根治 WebSocket 半开假死**：为 `ws_connect` 增加 `receive_timeout=45s` 并重构基于 `asyncio.Task` 的 `15s` 周期心跳循环；退出时确保取消心跳任务、关闭连接并触发断线回调。
* **REST 超时与错误精准分级**：每次 HTTP 请求显式设置 `15s` 总超时，防止阻塞 HA 共享会话；仅在 `401` / `424` / 业务码 `9006` 时判定为 Token 失效（避免 `429` 或 `400` 误触发重登把官方 App 踢下线）；修复 `api.py` 调试日志格式化字符串缺少 `%s` 的 Bug。

### 连接健康与下发容错 (`client.py`, `entity.py`)
* **修复断线“假在线”**：维护真实 WebSocket 状态与 **60 秒断线宽限期**。瞬断 60 秒内业务实体保持可用避免曲线毛刺；超过 60 秒未恢复则自动转为 `unavailable`，防止闭环温控系统读到冻结旧值。
* **指令下发全链路容错**：`control_device` 在遇到超时、网络抖动、429 或 5xx 时按 `1s -> 2s -> 4s` 指数退避重试最多 3 次；Token 过期仍走账号级共享锁刷新，避免多设备互踢。
* **新增连接诊断实体**（断线期间依然保持 `available=True`）：
  * `binary_sensor.*_cloud_connected`（实时 WS 在线态 + 断线原因/时间属性）
  * `sensor.*_last_update`（最后云端推送时间戳）
  * `sensor.*_reconnect_count`（累计重连次数）

### 平台修复与功能增强
* **修复生活热水（DHW）控制**：动态匹配设备实际支持的开关字段（`DHW_switch` / `WarmStar_Tank_Loading_Enable` / `Enabled_DHW`）并同步乐观状态；调节热水目标温度时镜像更新 `Current_DHW_Setpoint` / `DHW_readSetPoint`，消除 UI 回弹。
* **锅炉语义状态增强**：保留原始 `burn_status` 数字码以 100% 兼容上游自动化与 Vaillant SmartHeat，同时新增 `sensor.*_burn_status_text`（中文状态翻译）以及 `ch_burning`、`dhw_burning`、`anti_cycling_lock`（S.8 锁定）二元传感器。
* **实验性可写控制（默认禁用）**：新增 `number.*_heating_curve_setting` 与 `switch.*_weather_compensation_switch`（均默认禁用并归类为配置实体，防止与外部出水温度闭环控制器冲突）。
