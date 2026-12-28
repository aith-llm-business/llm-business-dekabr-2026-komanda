// Ставим тему до загрузки React, чтобы при открытии не мигал светлый фон.
(() => {
  let theme;
  try { theme = localStorage.getItem('sverka.theme'); } catch {}
  if (!['light', 'dark'].includes(theme))
    theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
})();
