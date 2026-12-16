/* PDF.js 6.5.438; static, local modules and on-demand slide rendering. */
import {getDocument, GlobalWorkerOptions} from './vendor/pdfjs/pdf.min.mjs';
GlobalWorkerOptions.workerSrc = new URL('./vendor/pdfjs/pdf.worker.min.mjs', import.meta.url).href;
GlobalWorkerOptions.rendererSrc = new URL('./vendor/pdfjs/pdf.renderer.min.mjs', import.meta.url).href;

const viewer = document.getElementById('presentation-viewer');
const stage = document.getElementById('slide-stage');
const status = document.getElementById('slide-status');
const counter = document.getElementById('slide-counter');
const previous = document.getElementById('slide-previous');
const next = document.getElementById('slide-next');
const fullscreen = document.getElementById('slide-fullscreen');
let pdf, slidePages = [], pageNumber = 1, revision = 0, renderTask;

function updateControls() {
  previous.disabled = !pdf || pageNumber === 1;
  next.disabled = !pdf || pageNumber === slidePages.length;
}

async function renderSlide() {
  if (!pdf || !stage.clientWidth || !stage.clientHeight) return;
  const request = ++revision;
  if (renderTask) renderTask.cancel();
  updateControls();
  viewer.setAttribute('aria-busy', 'true');
  try {
    const page = await pdf.getPage(slidePages[pageNumber - 1]);
    if (request !== revision) return;
    const natural = page.getViewport({scale: 1});
    const scale = Math.min(stage.clientWidth / natural.width, stage.clientHeight / natural.height);
    const viewport = page.getViewport({scale});
    // Limit very large backing buffers while retaining sharp Retina rendering.
    const ratio = Math.min(window.devicePixelRatio || 1, 3,
      Math.sqrt(16000000 / (viewport.width * viewport.height)));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.ceil(viewport.width * ratio));
    canvas.height = Math.max(1, Math.ceil(viewport.height * ratio));
    canvas.style.width = viewport.width + 'px';
    canvas.style.height = viewport.height + 'px';
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', `Presentation slide ${pageNumber} of ${slidePages.length}`);
    const task = page.render({canvasContext: canvas.getContext('2d'), viewport,
      transform: [ratio, 0, 0, ratio, 0, 0]});
    renderTask = task;
    await task.promise;
    if (request !== revision) return;
    // Swap only a completed slide; rapid navigation cannot paint stale pages.
    stage.replaceChildren(canvas);
    counter.textContent = `${pageNumber} / ${slidePages.length}`;
    status.textContent = '';
    viewer.setAttribute('aria-busy', 'false');
    renderTask = null;
  } catch (error) {
    if (request !== revision || error.name === 'RenderingCancelledException') return;
    console.error(error);
    status.textContent = 'Unable to render this slide. Please try another slide or reload the page.';
    viewer.setAttribute('aria-busy', 'false');
  }
}
function navigate(step) {
  if (!pdf) return;
  const target = Math.max(1, Math.min(slidePages.length, pageNumber + step));
  if (target !== pageNumber) {pageNumber = target; renderSlide();}
}
previous.addEventListener('click', () => navigate(-1));
next.addEventListener('click', () => navigate(1));
document.addEventListener('keydown', event => {
  if (event.altKey || event.ctrlKey || event.metaKey ||
      (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable="true"]')) ||
      !document.getElementById('about-menu').hidden) return;
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    event.preventDefault(); navigate(event.key === 'ArrowRight' ? 1 : -1);
  }
});
fullscreen.hidden = !document.fullscreenEnabled;
fullscreen.addEventListener('click', async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await viewer.requestFullscreen();
  } catch (error) {console.error(error); status.textContent = 'Fullscreen unavailable; slides remain available below.';}
});
document.addEventListener('fullscreenchange', () => {
  const active = document.fullscreenElement === viewer;
  fullscreen.setAttribute('aria-label', active ? 'Exit fullscreen' : 'Enter fullscreen');
  fullscreen.setAttribute('aria-pressed', String(active));
});
let resizeTimer;
new ResizeObserver(() => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(renderSlide, 100);
}).observe(stage);
try {
  pdf = await getDocument({url: new URL('./assets/FTKpresentation.pdf', import.meta.url).href,
    isEvalSupported: false}).promise;
  // Hide original PDF pages 9 and 10; displayed numbering remains consecutive.
  slidePages = Array.from({length: pdf.numPages}, (_, i) => i + 1).filter(page => page !== 9 && page !== 10);
  await renderSlide();
} catch (error) {
  console.error(error);
  status.textContent = 'The slideshow could not load. Please reload the page.';
  viewer.setAttribute('aria-busy', 'false');
}
