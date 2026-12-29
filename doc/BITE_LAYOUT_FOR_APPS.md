# Bite layouts: for the app and site developers

From 29 Dec 2026, before posting a Bite the author can choose where the card shows its **image**
and its **key points**. The model writes the Bite as before. The layout only changes the order
of the pieces; it doesn't change their content. The designs are in `design/bte posiioning theme`.

## 1. The layout object

```json
"Layout": { "Image": "middle", "KeyPoints": "start" }
```

| Field | Value | What the card shows |
|---|---|---|
| `Image` | `top` | The image above the title (today's card) |
| | `middle` | The image between the title and the text |
| | `hidden` | No image, even when the Bite has an `ImageUrl` |
| `KeyPoints` | `start` | A "Key takeaways" box right under the title |
| | `end` | The box after the text |
| | `inline` | No box: the bullet lines stay in the text where they are |

**Key points** are the Bite's own `KeyPoints` (up to 3, typed by the author) when it has any.
Otherwise they are the Summary's bullet lines (lines that start with `• `), which then leave the
text. **Text** is every other line. With `inline`, show own `KeyPoints` as the first bullets of
the text. Split the Summary on line breaks:

```js
const lines = bite.Summary.split("\n").map(l => l.trim()).filter(Boolean);
const points = lines.filter(l => l.startsWith("•")).map(l => l.replace(/^•\s*/, ""));
const text   = lines.filter(l => !l.startsWith("•"));
```

If the Summary's last line is only `#hashtags`, keep it at the very end of the card, below a
box at the `end`.

A Bite with no `ImageUrl` shows no image, whatever `Image` says.

The `/bonc` demo page has a working picker and card, in both Bite editors, to copy from:
`bite_service/app/static/bonc/bonc.js` (`cardHTML`, `layoutPickHTML`).

`Layout: null` means no layout was saved (every Bite from before, or one posted without it).
Show the **standard card**: image on top, key points after the text.

## 2. The four cards from the design

You can show these as four buttons, or as two toggles (Image and Key points). Both send the
same object.

| Card | Image | KeyPoints | Order on the card |
|---|---|---|---|
| Standard | `top` | `end` | image, title, text, key takeaways |
| Title first | `middle` | `end` | title, image, text, key takeaways |
| Key points first | `middle` | `start` | title, key takeaways, image, text |
| Text only | `hidden` | `inline` | title, text with its bullets |

The other combinations are allowed too, for example `top` + `start`.

## 3. The calls

1. **Create the draft:** `POST /v1/bite/draft` (no change). When it's done, `Data.BitePost.Layout`
   holds a suggested layout to open the picker with. The suggestion comes from the Bite's text,
   not from extra model work:
   - mostly figures in the points: key points first;
   - no bullets, or only bullets: `inline`;
   - otherwise standard.
2. **The author picks:** keep their choice in `BitePost.Layout`.
3. **Post:** `POST /v1/bite/draft/save` with the body as today, plus `Layout`.
   - The answer's `Data.Layout` is what was saved.
   - A bad value gives `400`, with `field: "Layout"`; nothing is saved.
4. **Show one Bite:** `GET /v1/bites/{BiteId}` (our Bite details) now has `Data.Layout`.
5. **Show a feed:** the backend's Bite lists don't have the layout. Ask for the Bites on screen
   in one call:

   ```
   GET /v1/bites/layouts?ids=<BiteId>,<BiteId>,...      (at most 50)
   ```

   ```json
   { "Success": true, "Message": null,
     "Data": { "Layouts": {
       "79c6de2b-1475-441f-840d-76377b1ce756": { "Image": "middle", "KeyPoints": "start" },
       "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d": null } } }
   ```

   The keys are lower-case BiteIds. A null value means show the standard card. No token is
   needed. A layout never changes after posting, so you can keep it for the session.

Base URLs: `https://boncaistageapi.boncnetwork.com/svm/bites` (staging) and
`https://boncaiprodapi.boncnetwork.com/svm/bites` (prod). The full spec is at `/docs`.

## 4. Not in this version

- Comparison (before and after) and step-by-step cards. These need the model to write new
  content.
- The Glance designs (quote, progress bar, two photos).
- Changing the layout after the Bite is posted.
