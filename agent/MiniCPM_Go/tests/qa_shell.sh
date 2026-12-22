#!/bin/sh
# Run via an existing SSH session as an unprivileged account.
set -eu
umask 077
PATH=/usr/bin:/bin
LC_ALL=C
export PATH LC_ALL
unset CDPATH ENV BASH_ENV CPATH CPLUS_INCLUDE_PATH LIBRARY_PATH GCC_EXEC_PREFIX COMPILER_PATH
uid=$(id -u)
[ "$uid" -ne 0 ] || {
    echo 'qa48_shell=FAIL stage=nonroot' >&2
    exit 1
}
work=$(mktemp -d /tmp/minicpm-qa48-XXXXXXXXXX)
readonly work
stage=setup
cleanup() {
    code=$?
    trap - 0 HUP INT TERM
    cd / || exit 1
    case "$work" in
        /tmp/minicpm-qa48-??????????)
            if [ -d "$work" ] && [ ! -L "$work" ] && [ "$(stat -c %u "$work")" = "$uid" ]; then
                rm -rf -- "$work" || {
                    code=1
                    stage=cleanup
                }
            else
                code=1
                stage=cleanup
            fi
            ;;
        *)
            code=1
            stage=cleanup
            ;;
    esac
    if [ "$code" -ne 0 ]; then
        printf 'qa48_shell=FAIL stage=%s rc=%s\n' "$stage" "$code" >&2
    else
        printf 'qa48_shell=PASS cleanup=ok\n'
    fi
    exit "$code"
}
trap cleanup 0
trap 'exit 130' HUP INT TERM
cd "$work"
[ "$(pwd -P)" = "$work" ]
[ "$(stat -c %a .)" = 700 ]
HOME=$work
TMPDIR=$work
export HOME TMPDIR
start=$(awk '{print $1}' /proc/uptime)
cat >sample.csv <<'CSV'
id,group,value,status
1,alpha,12,ok
2,beta,7,ok
3,alpha,4,ok
2,beta,7,ok
4,gamma,99,skip
5,beta,13,ok
6,gamma,20,ok
7,alpha,14,ok
8,beta,2,skip
CSV
cat >summary.cpp <<'CPP'
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <utility>
int main() {
    std::string row;
    if (!std::getline(std::cin,row) || row!="id,group,value,status") return 7;
    std::map<std::string,std::string> ids;
    std::map<std::string,std::pair<int,int>> summary;
    while (std::getline(std::cin,row)) {
        std::istringstream in(row);
        std::string id,group,raw,status;
        if (!std::getline(in,id,',') || !std::getline(in,group,',') ||
            !std::getline(in,raw,',') || !std::getline(in,status) ||
            id.empty() || id.find_first_not_of("0123456789")!=std::string::npos ||
            group.empty() || raw.empty() || raw.size()>4 ||
            raw.find_first_not_of("0123456789")!=std::string::npos ||
            (status!="ok" && status!="skip")) return 7;
        if (status=="skip") continue;
        const auto inserted=ids.emplace(id,row);
        if (!inserted.second) {
            if (inserted.first->second!=row) return 7;
            continue;
        }
        auto &item=summary[group];
        ++item.first;
        item.second+=std::stoi(raw);
    }
    if (!std::cin.eof()) return 8;
    for (const auto &entry:summary)
        std::cout<<entry.first<<','<<entry.second.first<<','<<entry.second.second<<'\n';
    return std::cout ? 0 : 8;
}
CPP
stage=compile
g++ -std=c++17 -Os -Wall -Wextra summary.cpp -o summary >build.out 2>&1
build_ms=$(awk -v s="$start" '{printf "%.0f",($1-s)*1000}' /proc/uptime)
stage=aggregate
./summary <sample.csv >actual.csv
printf 'alpha,3,30\nbeta,2,20\ngamma,1,20\n' >expected.csv
stage=filter
grep ',ok$' sample.csv >accepted.csv
sort accepted.csv >sorted.csv
uniq sorted.csv >unique.csv
[ "$(wc -l <accepted.csv)" -eq 7 ]
[ "$(wc -l <unique.csv)" -eq 6 ]
awk -F, '{n[$2]++; s[$2]+=$3} END {for (g in n) print g "," n[g] "," s[g]}' unique.csv >groups.csv
sort groups.csv >independent.csv
stage=stop_on_error
cat sample.csv >invalid.csv
printf '2,beta,800,ok\n' >>invalid.csv
set +e
(
    set -e
    ./summary <invalid.csv >rejected.csv
    printf 'unexpected\n' >continued
)
rejected=$?
set -e
[ "$rejected" -eq 7 ]
[ ! -e continued ]
[ ! -s rejected.csv ]
stage=statistics
cpu=$(awk '/^cpu[0-9]+ / {n++} END {print n+0}' /proc/stat)
ram=$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)
df -Pk . >space.txt
free=$(awk 'NR==2 {print int($4/1024)}' space.txt)
uptime=$(awk '{print int($1)}' /proc/uptime)
[ "$cpu" -gt 0 ] && [ "$ram" -ge 0 ] && [ "$free" -ge 0 ] && [ "$uptime" -ge 0 ] || exit 1
stage=checksum
digest=5ce58c98e60b538360e6313a97dd4877772849c665dd66469b31c97a42be469e
for f in actual.csv expected.csv independent.csv; do
    printf '%s  %s\n' "$digest" "$f" >>checks.sha256
done
sha256sum -c checks.sha256 >checks.out 2>&1
[ "$(wc -l <checks.out)" -eq 3 ]
printf 'build_ms=%s rows=9 accepted=7 distinct=6 groups=3 total=70\n' "$build_ms"
awk -F, '{printf "group=%s count=%d sum=%d\n",$1,$2,$3}' actual.csv
printf 'stop_on_error=ok rejected_rc=%s partial_output=0\n' "$rejected"
printf 'cpu_count=%s available_mib=%s disk_free_mib=%s uptime_s=%s\n' "$cpu" "$ram" "$free" "$uptime"
printf 'sha256=%s matching_reports=3\n' "$digest"
awk -v s="$start" '{printf "elapsed_ms=%.0f\n",($1-s)*1000}' /proc/uptime
