// theme before first paint, so the shell never flashes the wrong ground.
// a file and not an inline script: the content security policy runs only those
try {
    const saved = JSON.parse(localStorage.getItem('bea.appearance') || '{}');
    if (saved.theme) document.documentElement.dataset.theme = saved.theme;
} catch { /* a corrupt preference is not worth a broken boot */ }
