# 旧版体验重构（测试版）

## Windows 正式发版

发新版时，更新 `rebuild/version.py`，执行 `rebuild\windows\build.cmd`，待全量测试和打包自检通过后，将源码提交及 `v<版本号>` 标签推送到 GitHub。把用户可见的改动和验证结果写在发版提交正文中。Windows ZIP 和 SHA256 生成在 `releases/`，安装包完整解压后从 `Launch-Production.cmd` 启动。

未上线改动使用 `rebuild\windows\preview.cmd` 离线体验。预览版构建通过后只生成本地 EXE，不生成正式安装包。

以下为重构阶段的历史说明。

独立于旧程序及上一版desktop。保留旧版四页工作流，改为客户预录、纯编号扫码、只记录录入时间、本地运行、Cloudflare顺序接力同步。

当前已接入隔离Cloudflare测试环境；不是正式生产版本，不能直接用于真实双机业务。云端只有人工模拟资料。

在项目根目录安装 `rebuild/requirements.txt`，运行 `python -m rebuild`。首次未授权会强提示，可在提示内复制设备编号并输入管理员生成的授权码。正常同步仅启动、退出和手动按钮触发。

离线模拟：`python -m rebuild --local-demo --db data/rebuild-simulation-20261120/simulation.db`。

设计及状态见 `docs/旧系统体验清单与重构基线.md`、`docs/重构第一阶段验收.md`、`docs/重构第二阶段验收.md`。各阶段记录保留历史状态，当前以第四阶段验收为准。

运行测试：`python -m unittest discover -s rebuild/tests -v`，Tk用例需要真实图形会话。

备份在所选数据库旁的 `sync-backups/`；没有凭据。正式设备凭据与未确认授权请求只保存在操作系统凭据库。请勿把Mac数据文件或钥匙串复制到Windows。

第三阶段已完成可配置快捷键、快速折扣、重复确认、撤销审计、语音设置和PNG对账单。最新状态见 [第三阶段验收](../docs/重构第三阶段验收.md)。Windows真实语音、图片粘贴与可执行程序打包仍待最终实机验收。

第四阶段已完成自动可读本地备份、批量导入事务、发货与账号关联约束、明细移除恢复。详见 [第四阶段验收](../docs/重构第四阶段验收.md)。顶部“本地备份”可生成、验证并打开离线查看页面。

第五阶段已准备独立Windows构建包与交接材料：[Windows接续操作](../docs/重构Windows接续操作.md)。Windows执行 `rebuild\windows\build.cmd`，本地模拟预览执行 `rebuild\windows\preview.cmd`；尚未在Windows生成EXE。
