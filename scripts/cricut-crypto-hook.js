/**
 * Electron main-process require hook.
 * Captures the DeviceCommon AES-256-ECB key (from createCipheriv) so the
 * native Linux CricutDevice.exe can decrypt --new-comm-lib stdio frames.
 */
const crypto = require("crypto");
const fs = require("fs");

const logPath =
  process.env.CRICUT_CRYPTO_HOOK_LOG ||
  (process.env.CRICUT_HELPER_LOG_DIR
    ? `${process.env.CRICUT_HELPER_LOG_DIR}/crypto-hook.log`
    : "/tmp/cricut-crypto-hook.log");
const keyPath =
  process.env.CRICUT_BRIDGE_AES_KEY_FILE ||
  (process.env.CRICUT_HELPER_LOG_DIR
    ? `${process.env.CRICUT_HELPER_LOG_DIR}/bridge-aes.key`
    : "/tmp/cricut-bridge-aes.key");

const origCipher = crypto.createCipheriv;

function log(msg) {
  try {
    fs.appendFileSync(logPath, `${new Date().toISOString()} ${msg}\n`);
  } catch {
    /* ignore */
  }
}

crypto.createCipheriv = function (algo, key, iv, options) {
  const k = Buffer.isBuffer(key) ? key : Buffer.from(key);
  if (String(algo).toLowerCase() === "aes-256-ecb" && k.length === 32) {
    try {
      fs.mkdirSync(require("path").dirname(keyPath), { recursive: true });
      fs.writeFileSync(keyPath, `${k.toString("hex")}\n`);
      log(`wrote aes-256-ecb key -> ${keyPath}`);
    } catch (err) {
      log(`key write failed: ${err}`);
    }
  }
  return origCipher.call(this, algo, key, iv, options);
};

log("cricut-crypto-hook installed");
