import { createExtractorFromData } from 'node-unrar-js/esm/index.esm.js';
const isImg = n => /\.(jpe?g|png|webp|gif|avif|bmp)$/i.test(n) && !/(^|\/)(\.|__MACOSX)/.test(n);
onmessage = async e => {
  const { data, wasm, coverOnly } = e.data;
  try {
    const ex = await createExtractorFromData({ data, wasmBinary: wasm });
    let names = [...ex.getFileList().fileHeaders].filter(h => !h.flags.directory && isImg(h.name)).map(h => h.name);
    names.sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }));
    if (!names.length) throw new Error('empty');
    if (coverOnly) names = names.slice(0, 1);
    let n = 0;
    for (const f of ex.extract({ files: names }).files) {
      if (!f.extraction) continue;
      const url = await new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(new Blob([f.extraction])); });
      postMessage({ name: f.fileHeader.name, b64: url.slice(url.indexOf(',') + 1), n: ++n, total: names.length });
    }
    postMessage({ done: true, n });
  } catch (err) { postMessage({ error: String(err && err.message || err) }); }
};
