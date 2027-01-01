export type Theme = "light" | "dark";
const KEY = "ask-my-notes-theme";

export const savedTheme = (): Theme => (localStorage.getItem(KEY) === "dark" ? "dark" : "light");

/**
 * styles.css sets color-scheme from this attribute, and every color there uses light-dark().
 * Setting color-scheme directly here would not work: the build compiles light-dark() away.
 */
export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem(KEY, theme);
}
