# Sub-Store 自动部署

本目录维护 `WesPerez/Sub-Store:mine` 的 systemd 更新器。GitHub-hosted CI 验收来源镜像并发布 SquashFS 运行包和更新器。宿主 `sub-store-auto-update.timer` 约每两分钟调用 `sub-store-auto-update poll --apply`。

`project.json` 固定仓库、工作流及必需 job。运行包、来源镜像证据和更新器来自同一成功构建，完整源码 SHA、镜像 digest 和运行包校验和均需一致。只有生产分支向前推进的提交才可部署。上游重建使用 `deploy/upstream-transition.json`，见 [分支与发布](../../BRANCH_DEPLOYMENT.md)。现有 `config.example.json` 沿用首次部署时的配置格式，`kind` 仅用来与已安装更新器核对同一项目身份。宿主入口为 `native.py`，不再读取旧容器名和 Compose 服务名。原生更新器读取其中的更新开关、源镜像名称、健康探针、锁和数据目录。

宿主使用 Python 3.11+、git、curl、sha256sum、systemd 和已登录的 gh。systemd 挂载托管 CI 打包的 SquashFS 运行时，宿主无需 Docker 或安装构建依赖。

首次原生运行按 [自托管](../README.md) 安装正式服务。随后从该提交的托管 CI 产物安装更新器。

```sh
python3 -B deploy/auto-update/install.py --sha FULL_SHA --run-id RUN_ID --config /etc/sub-store/auto-update.json --enable
sub-store-auto-update check
sub-store-auto-update poll
sub-store-auto-update status
```

`check` 检查配置，`status` 读取最近一次轮询回执，`poll` 检查是否有可部署的版本，`poll --apply` 才执行切换。`retry` 用于解除已成功回退的候选隔离。数据待对账时，`retry` 继续报告未完成事务。

安装位置为 `/usr/local/lib/sub-store-auto-update/`，入口为 `/usr/local/sbin/sub-store-auto-update`；宿主配置为 `/etc/sub-store/auto-update.json`，状态与最近一组恢复点保存在 `/var/lib/sub-store-auto-update/sub-store/`。宿主配置、恢复状态和数据只允许 root 管理。

部署入口不设固定剩余磁盘空间门槛。应用产物先下载并校验，应用产物准备失败不会进入服务切换；既有备份、回滚、归档大小限制和完整性校验继续生效。CI 产物中转的全局 1 GiB 分配门槛属于 CI 控制器，不是本项目的部署条件。

升级前停止 Sub-Store 并复制普通目录数据，拒绝符号链接和特殊文件。恢复副本保留逐文件校验和。候选启动失败时，更新器停服并比较候选运行后的数据和停服快照。文件内容及清单一致时，切回上一版本并复验健康。发现数据改变时，更新器保留最新数据、原快照及 `native-pending.json`，保持服务停止并等待人工对账。先核对数据兼容性和目标版本，再按正式发布锁处理 `/opt/sub-store/native-hold`。验收成功后替代上一组由本更新器创建的恢复点。涉及不可逆格式迁移时，用 `deploy/auto-deploy.json` 的 `{"version":1,"automatic":false}` 暂停该提交的自动部署。

公共更新器和 CI 证据基线来自 Watchdeck；来源及本项目适配记录在仓库根的 `ci-baseline.json`。主分支选择、镜像证据、目录恢复和身份配置是本项目适配，其余交付协议保留基线行为。


### 备份容量与独立部署

备份容量统一采用随发布包携带的 `backup_capacity.py`（`actual-backup-v1`），不依赖本机 CI 控制器或中央配置。更新器在替换已有版本前制作恢复副本；停服/切换前预检，锁内实际复制前再次检查。无旧数据的首次安装不需要升级前恢复副本。

检查按本次复制对象的真实大小计算：普通文件按目标文件系统分配单元向上取整；SQLite 使用包含已提交 WAL 页的逻辑快照大小；目录、必要清单及 inode 按对象数量计算。不额外加固定 GiB、不乘任意倍数，也不把正在保留的旧备份算作将来可用的空间。备份失败不切换到新版本，原有事务恢复继续处理复制中磁盘耗尽等错误；容量预检是估算，不是空间预留。

成功备份作为最新完整恢复点保留；仅在替代关系和完整性确认后自动退役本更新器的旧恢复点。未完成、仍有引用、手工创建或归属不明的恢复对象不参与自动删除。新环境使用相同计算规则，备份路径仍由项目已有配置决定。CI 中转的 1 GiB 是另一个组件的暂存规则，不要求各应用也空出 1 GiB。
