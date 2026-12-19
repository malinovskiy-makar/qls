// Отдельная сборка pdf.js (грузится только при первом PDF): кладёт библиотеку в window.
import * as pdfjsLib from 'pdfjs-dist/legacy/build/pdf.mjs';

window.pdfjsLib = pdfjsLib;
