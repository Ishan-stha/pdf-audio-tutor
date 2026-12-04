# OCR benchmark

| OCR models | Scan quality | CER (lower is better) | Word recall | Accented-word recall | Seconds / page |
|---|---|---:|---:|---:|---:|
| doctr/fast (db_mobilenet_v3_large + crnn_mobilenet_v3_large) | clean | 1.0% | 96.4% | 90.9% | 1.2 |
| doctr/fast (db_mobilenet_v3_large + crnn_mobilenet_v3_large) | noisy | 1.1% | 96.7% | 90.9% | 1.5 |
| doctr/balanced (db_resnet50 + crnn_vgg16_bn) | clean | 0.6% | 97.8% | 100.0% | 3.7 |
| doctr/balanced (db_resnet50 + crnn_vgg16_bn) | noisy | 0.7% | 97.1% | 90.9% | 4.0 |
| doctr/transformer (fast_base + vitstr_small) | clean | 0.4% | 98.5% | 100.0% | 4.8 |
| doctr/transformer (fast_base + vitstr_small) | noisy | 1.5% | 96.4% | 100.0% | 5.0 |

Measured on the 2 text pages of `samples/sample-french-lesson.pdf` (English + French + pronunciation guides), CPU only. CER includes reading-order differences.

Regenerate: `cd backend && python scripts/ocr_benchmark.py --all-presets --out ../docs/ocr-benchmark.md`
