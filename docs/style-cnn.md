# Word font-style CNN

Classifies a single word image as **regular / bold / italic / bold-italic**. OCR (docTR) gives words
and boxes but no font style; in our textbooks style carries meaning (bold = French phrase,
italic = English translation, regular = explanation or pronunciation guide), so this restores it for
scanned pages. Code: `backend/app/style_cnn.py` (inference), `backend/training/train_style_cnn.py`
(this report is written by the training script).

## Data (synthetic, generated on the fly)

- Fonts from `C:/Windows/Fonts`: 26 families found. Families missing a style (e.g. Garamond
  has no bold-italic) are only sampled for the styles they have.
- **Training families (22)**: Arial, Times New Roman, Calibri, Cambria, Segoe UI, Consolas, Constantia, Corbel, Candara, Palatino Linotype, Book Antiqua, Garamond, Century Gothic, Lucida Sans, Gill Sans MT, Courier New, Rockwell, Tw Cen MT, Perpetua, Franklin Gothic, Bell MT, Tahoma.
- **Held-out families, never trained on (4)**: Georgia, Bookman Old Style, Verdana, Trebuchet MS.
- Words: 852 base words (English, French with accents/ligatures and elisions like `l’étage`,
  `n’est-ce`, and pronunciation respellings like `bohN-zhoohr`, `mah-dahm`), 142 of them held
  out for validation. Random capitalisation, trailing punctuation, parentheses `(Hello!)`, quotes.
- Rendering: PIL, x-height 8-40 px (log-uniform), ink coverage composited on paper.
- Scan/OCR augmentations: word box either the font line box (like a PDF text layer) or the ink box
  with random slack (-0.08..0.7 x-height each side, so also slightly cut), rotation ±1.5°, grey paper
  (20%), uneven lighting, ink grey level 0-90, down+up scaling (35%), Gaussian blur (50%), Gaussian
  noise (60%), contrast/brightness/gamma (50%), Otsu binarisation (8%), JPEG q25-92 (40%), RGB crops.
- Classes are sampled uniformly. 384,000 training samples (12 epochs x 32,000),
  every sample freshly rendered.

## Preprocessing (`style_cnn.preprocess`, shared by training and inference)

Grayscale -> resize to height 32 keeping aspect -> centre-crop to width 128 if wider -> invert if
light-on-dark (median < 90) -> contrast stretch from the grey-level histogram (1st percentile = ink
1.0, 90th percentile = background 0.0) -> left-align, zero-pad (background) to width 128.

## Architecture

One 4-way softmax (classes regular, bold, italic, bold_italic); `bold`/`italic` are read off the winning class and
`confidence` is its probability.

```
input 1x32x128
conv3x3(16)+BN+ReLU, maxpool2      -> 16x16x64
conv3x3(32)+BN+ReLU, maxpool2      -> 32x8x32
conv3x3(48)+BN+ReLU x2, maxpool2   -> 48x4x16
conv3x3(96)+BN+ReLU x2            -> 96x4x16
global mean pool ++ global max pool -> 192
dropout 0.3, linear -> 4
```

- Parameters: **165,172**; weights file `backend/app/weights/style_cnn.pt` 660 KB (float32 state_dict + config).
- Training: AdamW (lr 0.003, one-cycle, weight decay 5e-4), label smoothing 0.05, batch 128,
  CPU (11 threads, 6 data workers). **Training time: 11.4 min.**
  BatchNorm running statistics are recomputed over the last 40 training batches before each
  evaluation and before saving. The final weights are used (no checkpoint selection on validation).

| epoch | loss | train acc | val unseen fonts | val seen fonts | minutes |
|---|---|---|---|---|---|
| 1 | 0.670 | 77.5% | 92.5% | 91.0% | 1.4 |
| 2 | 0.390 | 92.7% | 96.2% | 95.4% | 2.3 |
| 3 | 0.344 | 94.6% | 95.5% | 95.4% | 3.2 |
| 4 | 0.326 | 95.3% | 96.2% | 96.2% | 4.1 |
| 5 | 0.309 | 95.9% | 96.9% | 96.6% | 5.0 |
| 6 | 0.302 | 96.2% | 97.5% | 96.9% | 5.9 |
| 7 | 0.295 | 96.5% | 97.2% | 97.5% | 6.8 |
| 8 | 0.283 | 97.0% | 97.2% | 97.4% | 7.8 |
| 9 | 0.275 | 97.3% | 97.9% | 97.6% | 8.7 |
| 10 | 0.272 | 97.4% | 98.0% | 97.6% | 9.6 |
| 11 | 0.268 | 97.6% | 98.1% | 97.8% | 10.5 |
| 12 | 0.266 | 97.7% | 98.1% | 97.8% | 11.4 |

## Results

Validation sets use held-out words. "Unseen fonts" = the held-out families, with the same random
degradations as training; "clean" = no degradations, PDF-like line box. "Seen fonts" = training
families, new samples and words.

**Validation, unseen fonts**: accuracy 98.1% (n=4000); bold yes/no 98.4%, italic yes/no 99.7%

| class | precision | recall | n |
|---|---|---|---|
| regular | 97.8% | 98.4% | 994 |
| bold | 98.6% | 97.6% | 961 |
| italic | 98.3% | 97.8% | 1025 |
| bold_italic | 97.6% | 98.5% | 1020 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | regular | bold | italic | bold_italic |
|---|---|---|---|---|
| regular | 978 | 11 | 4 | 1 |
| bold | 19 | 938 | 1 | 3 |
| italic | 2 | 0 | 1002 | 21 |
| bold_italic | 1 | 2 | 12 | 1005 |

Per family: Georgia 99.0%, Bookman Old Style 98.8%, Verdana 98.9%, Trebuchet MS 95.8%

**Validation, unseen fonts, clean**: accuracy 99.5% (n=2000); bold yes/no 99.8%, italic yes/no 99.7%

| class | precision | recall | n |
|---|---|---|---|
| regular | 98.1% | 100.0% | 477 |
| bold | 99.6% | 99.0% | 492 |
| italic | 100.0% | 99.2% | 502 |
| bold_italic | 100.0% | 99.6% | 529 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | regular | bold | italic | bold_italic |
|---|---|---|---|---|
| regular | 477 | 0 | 0 | 0 |
| bold | 5 | 487 | 0 | 0 |
| italic | 4 | 0 | 498 | 0 |
| bold_italic | 0 | 2 | 0 | 527 |

Per family: Georgia 100.0%, Bookman Old Style 99.0%, Verdana 100.0%, Trebuchet MS 98.8%

**Validation, seen fonts**: accuracy 97.8% (n=4000); bold yes/no 98.1%, italic yes/no 99.6%

| class | precision | recall | n |
|---|---|---|---|
| regular | 97.1% | 97.4% | 1027 |
| bold | 97.3% | 97.0% | 978 |
| italic | 98.8% | 97.9% | 1021 |
| bold_italic | 97.9% | 98.8% | 974 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | regular | bold | italic | bold_italic |
|---|---|---|---|---|
| regular | 1000 | 24 | 3 | 0 |
| bold | 24 | 949 | 1 | 4 |
| italic | 4 | 0 | 1000 | 17 |
| bold_italic | 2 | 2 | 8 | 962 |

Per family: Arial 98.1%, Times New Roman 99.5%, Calibri 97.5%, Cambria 96.6%, Segoe UI 99.4%, Consolas 98.0%, Constantia 96.7%, Corbel 94.9%, Candara 97.0%, Palatino Linotype 98.8%, Book Antiqua 97.0%, Garamond 96.4%, Century Gothic 97.9%, Lucida Sans 96.1%, Gill Sans MT 99.0%, Courier New 99.5%, Rockwell 96.4%, Tw Cen MT 97.0%, Perpetua 99.5%, Franklin Gothic 99.0%, Bell MT 98.6%, Tahoma 98.0%

## End-to-end check on the sample lesson

Page 1 of `samples/sample-french-lesson.pdf` rendered at 200 DPI; boxes from `page.get_text("words")`
(scaled x200/72), true style from the text-layer spans (bold = flags & 16, italic = flags & 2). The
page uses Charis SIL and Nimbus Sans Bold, which are not among the training fonts.

**Sample page 1, clean 200 DPI render, 152 words, 209 ms**: accuracy 94.7% (n=152); bold yes/no 94.7%, italic yes/no 100.0%

| class | precision | recall | n |
|---|---|---|---|
| regular | 92.2% | 100.0% | 94 |
| bold | 100.0% | 77.1% | 35 |
| italic | 100.0% | 100.0% | 23 |
| bold_italic | 0.0% | 0.0% | 0 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | regular | bold | italic | bold_italic |
|---|---|---|---|---|
| regular | 94 | 0 | 0 | 0 |
| bold | 8 | 27 | 0 | 0 |
| italic | 0 | 0 | 23 | 0 |
| bold_italic | 0 | 0 | 0 | 0 |

**Sample page 1, degraded (blur 1.0 px, noise 12, JPEG q60), 152 words, 76 ms**: accuracy 94.7% (n=152); bold yes/no 94.7%, italic yes/no 99.3%

| class | precision | recall | n |
|---|---|---|---|
| regular | 93.1% | 100.0% | 94 |
| bold | 100.0% | 77.1% | 35 |
| italic | 95.8% | 100.0% | 23 |
| bold_italic | 0.0% | 0.0% | 0 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | regular | bold | italic | bold_italic |
|---|---|---|---|---|
| regular | 94 | 0 | 0 | 0 |
| bold | 7 | 27 | 1 | 0 |
| italic | 0 | 0 | 23 | 0 |
| bold_italic | 0 | 0 | 0 | 0 |

## Additional checks (run by hand, not regenerated by the training script)

- **Where the sample-page errors are**: all 8 errors on the clean page are bold tokens predicted
  regular, and all are tiny: the stand-alone punctuation tokens `!` x2 and `?` x3 (PyMuPDF splits
  `Bonjour !` into two words), `Ça`, `À` and `Et`. Excluding punctuation-only tokens, accuracy is
  144/147 = 98.0%. Every pronunciation guide (regular) and translation (italic) was right.
- **Real OCR boxes on a real scan**: page 3 of the sample (page 2 rasterised at 150 DPI, no text
  layer) rendered at 200 DPI, words and boxes from docTR (db_resnet50 + parseq), true style taken
  from the matching words of page 2's text layer: **131/132 = 99.2%** correct (bold 99.2%,
  italic 100%); the one miss is a lone `!`.
- **Speed** (Intel Core Ultra 9 185H laptop, CPU, default torch threads): `classify_words` with 400
  boxes on a 1700x2200 page takes about 130-250 ms (about 55 ms of that is preprocessing).
  At load time BatchNorm is folded into the convolutions and the model runs channels-last, which
  gives the same outputs as the training graph about 2x faster.

## Limitations

- Each word is judged alone. Bold vs regular depends on stroke width relative to letter size, which
  scanning changes (ink spread, toner, thresholding); a heavy scan of regular text can look bold.
  Callers can smooth over a line or phrase (styles rarely change mid-phrase) or compare against
  the page's typical stroke weight using `style_probs`.
- Very short tokens (`!`, `?`, `a`, `(`, `Et`, `À`) carry little evidence; expect low confidence
  there and prefer the style of neighbouring words.
- Trained on synthetic renders of Windows fonts only. Unusual display faces, semibold/light weights,
  condensed faces, small caps, underlines, coloured or highlighted text are not modelled.
- Assumes dark text on a light background and roughly horizontal words (±1.5° in training).
- Words wider than 4x their box height are centre-cropped to the model width; the style is judged on
  the middle of the word.
