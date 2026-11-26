/** WebCrypto helpers for Phase 1 pairing secret generation and Phase 2 HMAC-SHA256 signing. */

const textEncoder = new TextEncoder();

function toHex(bytes: Uint8Array): string {
  let out = "";
  for (let i = 0; i < bytes.length; i += 1) {
    out += bytes[i].toString(16).padStart(2, "0");
  }
  return out;
}

/** Generate cryptographically random hex string (>= 64 hex chars for 32 bytes). */
export function generateRandomHex(byteLength = 32): string {
  const buf = new Uint8Array(byteLength);
  crypto.getRandomValues(buf);
  return toHex(buf);
}

export function generateNonce(): string {
  return generateRandomHex(16);
}

/**
 * Compute lowercase hex HMAC-SHA256 over canonical payload:
 *   `${clientId}:${timestamp}:${nonce}`
 * Matches `backend/app/handoff/service.py` exactly.
 */
export async function signHandoffTokenRequest(
  clientSecret: string,
  clientId: string,
  timestamp: number,
  nonce: string,
): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    textEncoder.encode(clientSecret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const message = `${clientId}:${timestamp}:${nonce}`;
  const signature = await crypto.subtle.sign("HMAC", key, textEncoder.encode(message));
  return toHex(new Uint8Array(signature));
}
