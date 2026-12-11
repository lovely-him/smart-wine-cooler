# 由 deploy.sh 加载，不单独执行
#
# 内存监控：timer 每分钟触发一次 oneshot 采样，平时不驻留进程。
# 采样脚本放板子的 $BOARD_DIR/tools/monitor/，数据写 $BOARD_DIR/monitor/mem.csv。
#
# BOARD_DIR 由 load_env 注入，晚于本文件被 source，所以路径在函数里算。

_monitor_dir() { printf '%s/tools/monitor' "$BOARD_DIR"; }
_monitor_unit() { printf '/etc/systemd/system/%s-monitor.service' "$SERVICE_NAME"; }
_monitor_timer_unit() { printf '/etc/systemd/system/%s-monitor.timer' "$SERVICE_NAME"; }

cmd_install_monitor() {
    require_ssh
    require_rsync

    local src=$ROOT/tools/monitor
    local dir service_path timer_path
    dir=$(_monitor_dir)
    service_path=$(_monitor_unit)
    timer_path=$(_monitor_timer_unit)

    [ -d "$src" ] || die "缺少 $src"

    local tpl=$HERE/assets/$SERVICE_NAME-monitor.service.in
    local timer=$HERE/assets/$SERVICE_NAME-monitor.timer
    [ -f "$tpl" ] || die "缺少 unit 模板: $tpl"
    [ -f "$timer" ] || die "缺少 timer 定义: $timer"

    rsync -a "$src/" "$SSH_TARGET:$dir/" || die "同步监控脚本失败"
    rsh "chmod +x '$dir/monitor.sh' && mkdir -p '$BOARD_DIR/monitor'" \
        || die "准备板子目录失败"

    local tmp
    tmp=$(mktemp)
    sed -e "s|@RUN_USER@|$BOARD_USER|g" \
        -e "s|@MONITOR@|$dir/monitor.sh|g" \
        "$tpl" >"$tmp"

    rsync -a "$tmp" "$SSH_TARGET:/tmp/$SERVICE_NAME-monitor.service" || die "传 unit 失败"
    rsync -a "$timer" "$SSH_TARGET:/tmp/$SERVICE_NAME-monitor.timer" || die "传 timer 失败"
    rm -f "$tmp"

    rroot "mv /tmp/$SERVICE_NAME-monitor.service '$service_path' \
        && mv /tmp/$SERVICE_NAME-monitor.timer '$timer_path' \
        && systemctl daemon-reload \
        && systemctl enable --now '$SERVICE_NAME-monitor.timer'" \
        || die "安装监控 timer 失败"

    log "已安装内存监控: $timer_path（每 60 秒采样一次）"
    log "  脚本 = $dir/monitor.sh"
    log "  数据 = $BOARD_DIR/monitor/mem.csv"
}

cmd_uninstall_monitor() {
    require_ssh

    local service_path timer_path
    service_path=$(_monitor_unit)
    timer_path=$(_monitor_timer_unit)

    rroot "systemctl disable --now '$SERVICE_NAME-monitor.timer' 2>/dev/null; \
        systemctl stop '$SERVICE_NAME-monitor.service' 2>/dev/null; \
        rm -f '$service_path' '$timer_path' && systemctl daemon-reload" \
        || die "卸载监控 timer 失败"
    log "已移除内存监控 timer（$BOARD_DIR/monitor/mem.csv 保留）"
}

cmd_monitor() {
    require_ssh
    rsh "'$(_monitor_dir)/monitor.sh' report $*"
}
