export function enableUpdates() {
  const card = document.querySelector<HTMLElement>("#update-card")!;
  const changes = card.querySelector<HTMLElement>("#update-changes")!;
  const info = card.querySelector<HTMLButtonElement>("#update-info")!;
  const notes = card.querySelector<HTMLElement>("#update-notes")!;
  const progress = card.querySelector<HTMLProgressElement>("progress")!;
  const later = card.querySelector<HTMLButtonElement>("#update-later")!;
  const install = card.querySelector<HTMLButtonElement>("#update-install")!;
  const message = card.querySelector<HTMLElement>("#update-message")!;
  later.onclick = () => { changes.hidePopover(); card.hidden = true; };
  install.onclick = () => { void window.helixSeed.installUpdate(); };

  window.helixSeed.onUpdate(status => {
    const { phase, size, version, current, percent } = status;
    const available = phase === "available" || phase === "error";
    card.hidden = false;
    card.querySelector("#update-heading")!.textContent = {
      available: "Update available", downloading: "Downloading update",
      preparing: "Verifying update", waiting: "Update ready",
      restarting: "Restarting HelixSeed", error: "Update failed"
    }[phase];
    card.querySelector("#update-version")!.textContent =
      "v" + current + "  →  v" + version + "   ·   " + Math.ceil(size / 1e6) + " MB";
    // GitHub release notes are untrusted text, never HTML.
    info.hidden = !available;
    if (!available) changes.hidePopover();
    if (available) notes.textContent = (status.notes || "No release notes were provided.")
      .replace(/^#{1,6}\s+/gm, "").replace(/^[-*] /gm, "• ")
      .replace(/\*\*|`/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");
    progress.hidden = phase !== "downloading";
    progress.value = percent ?? 0;
    message.classList.toggle("update-error", phase === "error");
    message.hidden = phase === "available";
    message.textContent = {
      available: "HelixSeed will wait for any active scan to finish.",
      downloading: percent + "% downloaded. You can keep scanning.",
      preparing: "Checking the download and unpacking files…",
      waiting: "HelixSeed will restart when this scan finishes.",
      restarting: "Your settings and saved searches will be kept.",
      error: status.error ?? "Please try again."
    }[phase];
    card.querySelector<HTMLElement>(".update-intro")!.hidden = phase === "error";
    later.parentElement!.hidden = !available;
    install.textContent = phase === "error" ? "Retry" : "Update and restart";
  });
}
