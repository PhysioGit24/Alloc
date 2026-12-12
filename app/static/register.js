document.getElementById('register').addEventListener('click', async () => {
  try {
    const code = document.getElementById('code').value;
    const opts = await postJSON('/auth/register/options', { code });
    opts.challenge = b64urlToBuf(opts.challenge);
    opts.user.id = b64urlToBuf(opts.user.id);
    (opts.excludeCredentials || []).forEach((c) => (c.id = b64urlToBuf(c.id)));
    const cred = await navigator.credentials.create({ publicKey: opts });
    await postJSON('/auth/register/verify', credentialToJSON(cred));
    window.location = '/';
  } catch (err) { showError(err); }
});
