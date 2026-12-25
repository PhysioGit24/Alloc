// The data key that encrypts the database, and the two ways to open it: passphrase, passkey.
// The data key is only extractable while it is being wrapped (first start, Settings); the worker always gets a non-extractable one.
const subtle = crypto.subtle;
const ITERATIONS = 600000;
const KW = { name: 'AES-KW', length: 256 };
const utf8 = text => new TextEncoder().encode(text);
const b64 = data => btoa(String.fromCharCode(...new Uint8Array(data)));
const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
const random = n => crypto.getRandomValues(new Uint8Array(n));

export const newDataKey = () => subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
const wrap = async (dataKey, wrapper) => b64(await subtle.wrapKey('raw', dataKey, wrapper, 'AES-KW'));
const unwrap = (wrapped, wrapper, extractable) =>
  subtle.unwrapKey('raw', bytes(wrapped), wrapper, 'AES-KW', 'AES-GCM', extractable, ['encrypt', 'decrypt']);

async function derive(secret, params) {
  const base = await subtle.importKey('raw', secret, params.name, false, ['deriveKey']);
  return subtle.deriveKey(params, base, KW, false, ['wrapKey', 'unwrapKey']);
}
const fromSecret = (secret, info) => derive(secret, { name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(0), info: utf8(info) });
const fromPassphrase = (passphrase, salt, iterations) =>
  derive(utf8(passphrase.normalize('NFKC')), { name: 'PBKDF2', hash: 'SHA-256', salt, iterations });

export async function sealPassphrase(dataKey, passphrase) {
  const salt = random(16);
  return { salt: b64(salt), iterations: ITERATIONS, wrapped: await wrap(dataKey, await fromPassphrase(passphrase, salt, ITERATIONS)) };
}
export const openPassphrase = async (slot, passphrase, extractable = false) =>
  unwrap(slot.wrapped, await fromPassphrase(passphrase, bytes(slot.salt), slot.iterations), extractable);

export async function passkeyPossible() {
  if (!window.PublicKeyCredential || !await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable()) return false;
  const can = await PublicKeyCredential.getClientCapabilities?.();
  return can?.['extension:prf'] !== false;
}

/** The secret the passkey gives for this salt, after Face ID or fingerprint; undefined if it can't give one. */
async function prf(id, salt) {
  const got = await navigator.credentials.get({ publicKey: {
    challenge: random(32), rpId: location.hostname, userVerification: 'required',
    allowCredentials: [{ type: 'public-key', id }], extensions: { prf: { eval: { first: salt } } } } });
  return got.getClientExtensionResults().prf?.results?.first;
}

/** Makes a passkey and seals the data key with it; null if this device's passkeys can't do that. */
export async function createPasskey(dataKey) {
  const salt = random(32);
  const made = await navigator.credentials.create({ publicKey: {
    challenge: random(32), rp: { name: 'Alloc', id: location.hostname },
    user: { id: random(32), name: 'Alloc', displayName: 'Alloc' },
    pubKeyCredParams: [{ type: 'public-key', alg: -7 }, { type: 'public-key', alg: -257 }],
    authenticatorSelection: { authenticatorAttachment: 'platform', userVerification: 'required', residentKey: 'preferred' },
    extensions: { prf: { eval: { first: salt } } } } });
  const result = made.getClientExtensionResults().prf;
  // Some browsers only give the secret on the first use, not when the passkey is made.
  const secret = result?.results?.first || (result?.enabled ? await prf(made.rawId, salt) : undefined);
  if (!secret) return null;
  return { id: b64(made.rawId), salt: b64(salt), wrapped: await wrap(dataKey, await fromSecret(secret, 'alloc passkey')) };
}

export async function openPasskey(slot, extractable = false) {
  const secret = await prf(bytes(slot.id), bytes(slot.salt));
  if (!secret) throw new Error('This passkey can no longer unlock Alloc. Use your passphrase.');
  return unwrap(slot.wrapped, await fromSecret(secret, 'alloc passkey'), extractable);
}
