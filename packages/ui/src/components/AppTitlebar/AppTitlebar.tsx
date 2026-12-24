import emblemUrl from "../../assets/wenyi-emblem.png";
import { platform } from "../../platform";
import { WindowControls } from "../WindowControls/WindowControls";
import "./AppTitlebar.css";

/**
 * Self-drawn titlebar for a frameless native window: the wenyi emblem + wordmark on a drag
 * region (the host's drag region also maximizes on double-click), with the caption keys at the
 * fixed top-right corner. Hosts without window chrome (the Web app, macOS with its native
 * titlebar) render nothing here.
 */
export function AppTitlebar() {
  if (!platform().capabilities.window) return null;
  return (
    <header className="app-titlebar">
      <div className="app-titlebar__drag" data-tauri-drag-region="">
        <div className="app-titlebar__brand">
          <img className="app-titlebar__mark" src={emblemUrl} alt="" width={18} height={18} draggable={false} />
          <span className="app-titlebar__word">wenyi</span>
        </div>
      </div>
      <WindowControls />
    </header>
  );
}
