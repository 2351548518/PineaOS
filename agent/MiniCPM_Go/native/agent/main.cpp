#include "runtime/local.hpp"
#include "models/model.hpp"
#include "runtime/session.hpp"
int main(int argc, char **argv) {
    umask(0077);
    signal(SIGPIPE, SIG_IGN);
    if (argc != 2 || geteuid() == 0)
        return 64;
    alarm(95);
    try {
        native_agent::Job job(argv[1]);
        try {
            if (job.mode == "4" && job.input.rfind("agent-goal ", 0) == 0)
                native_agent::session::run(job);
            else if (job.mode == "4")
                native_agent::local(job);
            else
                native_agent::model(job);
        } catch (const invalid_argument &e) {
            job.complete("failed", e.what());
        } catch (...) {
            job.complete("failed", "任务未完成，请查看本地回执。没有自动重放。");
        }
        return 0;
    } catch (...) {
        return 70;
    }
}
