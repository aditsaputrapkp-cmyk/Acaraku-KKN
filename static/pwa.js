const standalone = matchMedia('(display-mode: standalone)');
let installPrompt;
let installed = false;

export function isInstalled() {
  return installed || standalone.matches || navigator.standalone === true;
}

window.addEventListener('beforeinstallprompt', event => {
  event.preventDefault();
  installPrompt = event;
});

function syncInstallButtons() {
  for (const control of document.querySelectorAll('[data-action="install-app"]')) {
    control.hidden = isInstalled();
  }
}

window.addEventListener('appinstalled', () => {
  installed = true;
  installPrompt = undefined;
  syncInstallButtons();
});
standalone.addEventListener('change', syncInstallButtons);

export async function requestInstall() {
  if (!installPrompt) return false;
  const prompt = installPrompt;
  installPrompt = undefined;
  try {
    await prompt.prompt();
    const choice = await prompt.userChoice;
    if (choice.outcome === 'accepted') {
      installed = true;
      syncInstallButtons();
    }
    return true;
  } catch {
    return false;
  }
}

if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('/sw.js').catch(error => console.warn('Pemasangan AcaraKu belum tersedia.', error));
}
