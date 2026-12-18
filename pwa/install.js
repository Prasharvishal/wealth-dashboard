(() => {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/__mavi_pwa/sw.js", {scope: "/"}).catch(() => {});
  }
  let installEvent;
  let installButton;
  const standalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  function removeButton() {
    installButton?.remove();
    installButton = undefined;
  }
  function showButton(manual = false) {
    if (standalone() || installButton) return;
    installButton = document.createElement("button");
    installButton.type = "button";
    installButton.className = "mavi-install";
    installButton.textContent = "Install Vault";
    installButton.addEventListener("click", async () => {
      if (installEvent) {
        await installEvent.prompt();
        const choice = await installEvent.userChoice;
        installEvent = undefined;
        if (choice.outcome === "accepted") removeButton();
      } else if (manual) {
        const dialog = document.createElement("dialog");
        dialog.className = "mavi-install-dialog";
        const title = document.createElement("h2");
        title.textContent = "Install MAVI Vault";
        const copy = document.createElement("p");
        copy.textContent = "In Safari, open Share, choose Add to Home Screen, then tap Add.";
        const close = document.createElement("button");
        close.textContent = "Done";
        close.onclick = () => dialog.close();
        dialog.append(title, copy, close);
        dialog.addEventListener("close", () => dialog.remove());
        document.body.append(dialog);
        dialog.showModal();
      }
    });
    document.body.append(installButton);
  }
  window.addEventListener("beforeinstallprompt", event => {
    event.preventDefault();
    installEvent = event;
    showButton();
  });
  window.addEventListener("appinstalled", removeButton);
  const ready = () => {
    if (/iPhone|iPad|iPod/.test(navigator.userAgent) && !standalone()) showButton(true);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready);
  else ready();
})();
