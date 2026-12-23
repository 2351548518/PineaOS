#pragma once
#include "run.hpp"
#include <openssl/evp.h>

namespace native_agent::inputs {
// Local change detection only. Never expose attachment or workspace
// fingerprints to a provider, tool, chat transcript or user-visible log.
inline string fingerprint(const string &data) {
    unsigned char bytes[EVP_MAX_MD_SIZE];
    unsigned int n = 0;
    check(EVP_Digest(data.data(), data.size(), bytes, &n, EVP_sha256(), nullptr) == 1 && n == 32,
          "无法核对输入版本");
    unsigned char encoded[45];
    check(EVP_EncodeBlock(encoded, bytes, int(n)) == 44, "无法核对版本");
    return string(reinterpret_cast<const char *>(encoded), 44);
}
} // namespace native_agent::inputs
