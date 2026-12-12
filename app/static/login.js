document.getElementById('signin').addEventListener('click', async () => {
  try {
    const opts = await postJSON('/auth/login/options');
    opts.challenge = b64urlToBuf(opts.challenge);
    (opts.allowCredentials || []).forEach((c) => (c.id = b64urlToBuf(c.id)));
    const cred = await navigator.credentials.get({ publicKey: opts });
    await postJSON('/auth/login/verify', credentialToJSON(cred));
    window.location = '/';
  } catch (err) { showError(err); }
});
