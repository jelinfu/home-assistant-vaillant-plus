# Vaillant Plus (Local Enhanced Edition)

基于 [`daxingplay/home-assistant-vaillant-plus`](https://github.com/daxingplay/home-assistant-vaillant-plus) (`v2.0.0`) 本地化复刻并深度加固的 Home Assistant 自定义集成（保留 `domain: vaillant_plus`，兼容 **familyCONNECT 智能网关** 与 **vSMART 威精灵**）。

---

## 相比原版的核心改进

1. **内嵌并加固云端协议层 (`api/`)**：
   - 移除外部 PyPI 包依赖（`requirements: []`），全部通信逻辑本地可控；
   - 修复原版 `vaillant-plus-cn-api` WebSocket 未设 `receive_timeout`、单次 watchdog 不续期导致的**半开连接永久假死**问题（现为 `15s` 心跳 + `45s` 接收超时自动重连）；
   - 修复 REST 请求无显式超时、4xx 错误误触发重登互踢、以及开启 Debug 日志报 `TypeError` 的 Bug。
2. **修复“假在线”问题（真实 WS 状态 + 60s 宽限期）**：
   - 60 秒内瞬断重连保持实体可用（避免历史曲线断档）；
   - 超过 60 秒仍未恢复时自动将业务实体标为 `unavailable`，防止外部供暖控制器（如 **Vaillant SmartHeat**）误读冻结的旧温度或燃烧状态。
3. **指令下发全链路容错**：
   - `control_device` 支持 Token 过期共享锁刷新 + 网络超时 / 429 / 5xx 指数退避重试（最多 3 次）。
4. **修复生活热水（DHW）控制与新增锅炉语义/诊断实体**：
   - 动态适配不同机型的热水开关属性，消除目标温度乐观回弹；
   - 保留全部原有 `unique_id` 与实体 ID，新增：`云端连接状态`、`最后云端推送时间`、`云端重连次数`、`锅炉运行状态`（S 码中文解析）、`采暖燃烧中`、`生活热水燃烧中`、`防频繁启停锁定 (S.8)`；
   - 新增默认禁用的实验性配置实体：`采暖曲线设定（实验性）` 与 `气候补偿开关（实验性）`（若使用 SmartHeat Mode A 控出水温度，请保持气候补偿开关关闭）。

---

## 部署到 UTM HAOS（原地零迁移替换）

本集成复用 `vaillant_plus` 域名、所有既有实体 `unique_id` 以及已保存的 `Token` 序列化格式，因此**无需删除原有集成或重新配置实体绑定**。

### 方式 A：通过 SSH / Samba 直接覆盖替换（最快）
1. 在 HAOS 终端或 Samba 共享中将本仓库的 `custom_components/vaillant_plus` 完整覆盖到 `/config/custom_components/vaillant_plus`（建议先备份旧目录，如果之前通过 HACS 安装了原版，可先在 HACS 中忽略或移除原仓库条目以免被旧版本覆盖）。
2. 重启 Home Assistant。
3. 重启后检查：
   - 原有实体（如 `climate.zhi_neng_wang_guan`、`sensor.flow_temperature`、`sensor.burn_status` 等）与历史曲线无缝延续；
   - 设备页诊断区自动出现 `云端连接状态`、`最后云端推送时间`、`云端重连次数` 与 `锅炉运行状态`。

### 方式 B：推送到你自己的 GitHub 仓库并通过 HACS 管理
1. 将本仓库 push 到你个人的 GitHub 仓库；
2. 若此前已通过 HACS 安装过原版 `daxingplay/home-assistant-vaillant-plus`，先在 HACS 中移除原集成条目（注意：**不要**在 HA「设备与服务」中删除集成配置项）；
3. 在 HACS -> 自定义存储库（Custom repositories）添加你的 GitHub 仓库地址（类别选 `Integration`），下载并重启 Home Assistant 即可。

---

## 本地运行单元测试

```bash
python3 -m venv .venv
.venv/bin/pip install pytest pytest-asyncio aiohttp voluptuous
.venv/bin/pytest -v
```
