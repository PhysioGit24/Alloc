// Minimal WebAuthn helpers (no external libraries, so the strict CSP can stay 'self' only).
// A Hebrew page carries its words as JSON (base.html); anything missing stays English.
const words = JSON.parse((document.getElementById('words') || {}).textContent || '{}');
const t = (text, values) => (words[text] || text).replace(/\{(\w+)\}/g, (m, k) => (values && k in values ? values[k] : m));
const b64urlToBuf = (s) => {
  s = s.replace(/-/g, '+').replace(/_/g, '/');
  while (s.length % 4) s += '=';
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer;
};
const bufToB64url = (buf) =>
  btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
    credentials: 'same-origin',
  });
  if (!res.ok) {
    let detail = t('Something went wrong.');
    try { detail = (await res.json()).detail || detail; } catch (e) {}
    throw new Error(t(detail));
  }
  return res.json();
}

function credentialToJSON(cred) {
  const r = cred.response;
  const out = {
    id: cred.id,
    rawId: bufToB64url(cred.rawId),
    type: cred.type,
    clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
    response: { clientDataJSON: bufToB64url(r.clientDataJSON) },
  };
  if (r.attestationObject) {
    out.response.attestationObject = bufToB64url(r.attestationObject);
    if (r.getTransports) out.response.transports = r.getTransports();
  }
  if (r.authenticatorData) {
    out.response.authenticatorData = bufToB64url(r.authenticatorData);
    out.response.signature = bufToB64url(r.signature);
    out.response.userHandle = r.userHandle ? bufToB64url(r.userHandle) : null;
  }
  return out;
}

function showError(err) {
  const el = document.getElementById('msg');
  if (el) el.textContent = err.name === 'NotAllowedError' ? t('Cancelled or timed out. Try again.') : err.message;
}
