# Bite layouts and cards: for the app and site developers

From 29 Dec 2026, before posting a Bite the author can choose where the card shows its **image**
and its **key points**, and give the card its own pieces: a **tag**, a **callout** box, and a
**comparison** or **steps** block. Every card uses one **theme** (section 6). The model writes the
Bite as before; the pieces are written on request (section 5), and the author edits all of it.
The designs are in `design/bte posiioning theme`.

## 1. The layout object

```json
"Layout": { "Image": "middle", "KeyPoints": "start",
            "Style": "standard", "Tag": "Market pulse",
            "Callout": { "Label": "Key metric", "Text": "70-80% AI resolution" },
            "Comparison": null, "Steps": null }
```

The positions (`Image`, `KeyPoints`) are below. The card's pieces are in section 5.

| Field | Value | What the card shows |
|---|---|---|
| `Image` | `top` | The image above the title (today's card) |
| | `middle` | The image between the title and the text |
| | `hidden` | No image, even when the Bite has an `ImageUrl` |
| `KeyPoints` | `start` | A "Key takeaways" box at the very top of the card: above the image, the tag and the title |
| | `middle` | The box right before the text: under the image when the image is in the `middle`, otherwise under the title |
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
| Key points first | `middle` | `start` | key takeaways, title, image, text |
| Text only | `hidden` | `inline` | title, text with its bullets |

The other combinations are allowed too, for example `top` + `start` (key takeaways, image, title, text).

**The app's key points choice** (with the image between the title and the text, `Image: "middle"`):

| App label | `KeyPoints` | Order on the card |
|---|---|---|
| At the top | `start` | key takeaways, title, image, text |
| In the middle | `middle` | title, image, key takeaways, text |
| At the end | `end` | title, image, text, key takeaways |

`db/bite_card.sql` has run on Staging and Prod, so every value here saves as it is, `middle` too.

## 3. The calls

(Section 5 adds the card's pieces to the same flow.)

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

- The Glance designs (quote, progress bar, two photos).
- Changing the layout after the Bite is posted.

## 5. The card's pieces: tag, callout, comparison, steps

| Field | What the card shows | Where |
|---|---|---|
| `Tag` | A cyan chip, upper case: "⚡ MARKET PULSE". At most 30 characters. | Right above the title |
| `Callout` | A box: the `Label` in cyan upper case with a colon ("KEY METRIC:"), then the `Text`. Labels: Key metric, Highlight, Takeaway, Key shift, Protocol, or the author's own. | At the end of the card, after the text and any box at the end. A **Takeaway** callout is a key point instead: it goes where `KeyPoints` says (under the Key takeaways box, or alone there when a block says the points), and with `KeyPoints: "inline"` it is the last line of the text, with no box |
| `Style: "comparison"` + `Comparison` | Two columns: `Left` (the old way, amber border) and `Right` (the new way, cyan border). Each has an upper-case `Label` and 1 to 4 `Items` as bullets. | Where `BlockPosition` says |
| `Style: "steps"` + `Steps` | Numbered boxes "01", "02"... each with a bold `Title` and a smaller `Text`. 2 to 5 steps. | Where `BlockPosition` says |

With `Style` comparison or steps, the block has its own place, **`BlockPosition`**: `start` (at the
very top of the card, above the image and the title, like the key points), `middle` (right before
the text) or `end` (after the text). If it isn't sent, it takes the key
points' place (`end` with `KeyPoints: "end"`, otherwise `start`); answers always carry it. When the
block and the key points are in the same place, draw the block first. The Summary's `• ` lines are
then **not** shown, because the block says them; the other lines of the Summary are the text as
usual. Any field can be null: show nothing for it.

**Writing them with AI** (from the finished Bite, never the article; a few seconds each):

```
POST /v1/bite/card
{ "Headline": "...", "Summary": "<the Bite as edited>", "Kind": "extras", "Wait": true }
```

| `Kind` | `Data.Result` has |
|---|---|
| `extras` | `Tag` and `Callout` |
| `comparison` | `Comparison` and a "Key shift" `Callout` |
| `steps` | `Steps` and a "Takeaway" `Callout` |

Our demo asks for `extras` as soon as the draft is ready, and for `comparison` or `steps` when the
author first picks that card. Copy the answer into the author's `Layout`; they can change every word.
`Warnings` in the answer:
- `number_not_in_source`: a figure the Bite doesn't have; ask the author to check it.
- `sides_alike`: both sides say the same thing. This happens when the Bite has no real before and
  after; tell the author to edit it or pick another card.

**Saving:** send them in `Layout` with `POST /v1/bite/draft/save`. Limits: Tag 30, Callout label
24 and text 120, side label 24, item 60, step title 50 and text 100 characters. If `Style` is
comparison or steps, the block is required (`400` with `field: "Layout"` otherwise). Before
`db/bite_card.sql` has run on a database, only the positions are saved and the save's `Message` says so.

**Comparison and Steps as formats (picked before the AI writes, since 30 Dec 2026).** The format
picker can offer Comparison and Steps beside Brief, Highlights and the rest, with two ticks:
**Add brief** and **Add takeaway**. Send them with the draft:

```
POST /v1/bite/draft
{ "Body": "...", "Format": "comparison", "AddBrief": true, "AddTakeaway": true, "Wait": true }
```

- **One job, two model calls:** the AI writes the Bite, then its comparison or steps from the
  **article**, with the Bite beside it (some seconds more). So the steps are the article's own, in
  its order ("First… Then… After that…"), and figures are copied as the article writes them
  ("two-thirds" stays "two-thirds"). The stream sends a `card` event between the two.
- **The takeaway is one short, complete sentence** that fits its callout (120 characters). If the
  AI still writes a longer one, it is asked to say it again shorter, so it is not cut with "…".
- **The card is in the order picked:** the brief, then the block, then the takeaway.
  `BitePost.Layout` comes back ready, with `Style`, the block, `KeyPoints: "end"` (so the block
  comes after the brief), `BlockPosition: "end"`, and the takeaway as the `Takeaway` callout, which
  follows `KeyPoints` like a key point. So the card reads brief, block, takeaway; the author can then
  move the block (`BlockPosition`) and the takeaway (`KeyPoints`, or into the text with `inline`).
- **The `Summary`** keeps the intro and the bullet points, but not the takeaway (the callout says
  it). A reader that ignores `Layout` still gets the whole Bite.
- **Ticks:** with no ticks, the card is the block alone. They are ignored for the other formats.
- **The author can change it afterwards:** move the block like any key points, and edit every
  piece, before posting.
- **If the block can't be written,** the Bite still comes back as a standard card, with a
  `card_not_written` warning.

**Translating a Bite with its card.** Send the Bite's `Layout` with `POST /v1/bite/translate`
(next to `Headline`, `Summary` and `Hashtags`). The tag, the callout's text, the comparison's
labels and points, and the steps are translated in the same call, and `Result.Layout` is that
layout with the translated words. Show it with the translated Bite, and send it with the save if
the author keeps the translation.

- The positions (`Image`, `KeyPoints`, `BlockPosition`) and `Style` stay as sent.
- The callout's `Label` stays as sent when it's one the apps know (`Key metric`, `Highlight`,
  `Takeaway`, `Key shift`, `Protocol`): it's a key (a `Takeaway` goes with the key points), so show
  it in the app's own words for the reader's language. An author's own label is translated.
- A piece the AI leaves out keeps its original words, and every piece keeps the lengths above.
- `Warnings` cover the card too. `untranslated_words` lists the words, as written, that are not words of
  the language: half in English letters ("मार्केट पULSE"), an everyday English word ("bulbs"), or a
  sign written twice. The AI is asked once more, naming those words, before you get the answer, so
  if they are still there, show the author the warning and ask them to fix those words. Names and
  abbreviations (GreenPack, LED) are not flagged. From Hinglish into English, `name_left_out` lists
  names of the Bite the translation lost ("Chakan"; a name of the points must be in the translated
  points, not only in the headline), after asking once more: show it the same way.
  A wrong word that is a real word can't be caught:
  ask the author to read the translation before posting.

## 6. The theme (one card for every Bite)

| Token | Value |
|---|---|
| Page background | `#090D14` |
| Card | `#0D1321` |
| Panels (callout, steps) | `#131B2C`, border `#1F2A3D` |
| Headline text | `#FFFFFF` |
| Body text | `#CBD5E1` |
| Meta text | `#94A3B8` |
| Accent (tag chip, labels, Key takeaways box, "Read full post") | `#00D2FF` |
| Comparison's left side | `#F5B301` (amber) |
| Font | Inter |
| Headline | Inter Bold 20 |
| Body | Inter Regular 15 |
| Meta and tags | Inter Medium 12 |

**Background** names: the app's four themes `creative`, `classic`, `editorial` and `midnight`
(its default), and the six older ones (`ocean`, `sunset`, `forest`, `royal`, `teal`, `night`) for
Bites saved before them. The save returns the name as sent; draw each one in its own colours.

The same card size and action bar for every layout. The author's Background and Font choices still
style the cover's text card (a Bite with no photo), not the card itself. Our demo's styles are in
`bite_service/app/static/bonc/bonc.css` (search for "The BONC Bite theme").
