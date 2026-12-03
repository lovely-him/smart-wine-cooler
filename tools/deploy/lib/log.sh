# 由 deploy.sh 加载，不单独执行

log()  { printf '[deploy] %s\n' "$*"; }
warn() { printf '[warn]   %s\n' "$*" >&2; }
die()  { printf '[fail]   %s\n' "$*" >&2; exit 1; }
