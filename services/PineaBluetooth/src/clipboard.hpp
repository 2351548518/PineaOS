// Only an opaque generation is published. Message text stays in this process;
// reading the keyboard marker never returns the body or renews discovery.
static string clip_text, clip_id;
static gint64 clip_end;
static void clear_clip() {
    unlink((audio_dir + "/clip").c_str());
    clip_id.clear();
    clip_text.clear();
    clip_end = 0;
}
static bool share(const string &text) {
    const auto temp = audio_dir + "/clip.tmp";
    string id = to_string(g_get_monotonic_time());
    int fd = open(temp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0)
        return false;
    bool saved = write(fd, id.data(), id.size()) == (ssize_t)id.size();
    close(fd);
    if (!saved || rename(temp.c_str(), (audio_dir + "/clip").c_str())) {
        unlink(temp.c_str());
        return false;
    }
    clip_id = id;
    clip_text = text;
    clip_end = now() + 120000;
    return true;
}
static string get_clip(const string &key) {
    if (clip_id.empty() || key != "paste " + clip_id + "\n" || now() >= clip_end)
        return "";
    return clip_text;
}
