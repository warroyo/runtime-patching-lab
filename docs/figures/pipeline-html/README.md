# Pipeline diagram (HTML)

The post's "pipeline in one picture" figure, as HTML and CSS instead of an image.

- `diagram.html`: the figure. Paste it into the post's `index.md` (the blog renders raw HTML).
- `diagram.css`: its styles. Put it in the post bundle and load it with
  `{{< bundle-asset "diagram.css" >}}`. Colors come from the blog's color scheme
  variables, with the same values as fallbacks.
- `preview.html`: opens the figure on its own, for checking. `preview.png` is a render.

Two columns at every width; below 560px the columns get compact so the two paths stay side by side (`preview-mobile.png`).
