/* Shared header interactions and responsive wordmark; no map/data dependencies. */
(()=>{
  // Header disclosure is independent of map initialization and tile requests.
  const header = document.getElementById('site-header');
  const aboutButton = document.getElementById('about-button');
  const aboutMenu = document.getElementById('about-menu');
  function closeAbout(returnFocus=false) {
    aboutMenu.hidden=true;aboutButton.setAttribute('aria-expanded','false');
    if(returnFocus)aboutButton.focus();
  }
  aboutButton.addEventListener('click',()=>{
    const opening=aboutMenu.hidden;
    aboutMenu.hidden=!opening;aboutButton.setAttribute('aria-expanded',String(opening));
  });
  // Capture outside clicks before the map handles/stops their propagation.
  document.addEventListener('click',event=>{
    if(!header.contains(event.target))closeAbout();
  },true);
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&!aboutMenu.hidden){closeAbout(true);event.preventDefault();}
  },true);
  // Fit the title to the combined dashboard/count-box span on resize only.
  const siteTitle=document.querySelector('.site-title');
  const summaryBox=document.querySelector('.summary-count');
  const dashboardBox=document.querySelector('.dashboard-panel');
  if(siteTitle) {
    const fitTitle=()=>{
      // Measure the rendered spans so each real font face/weight contributes
      // its actual width. All components then scale by the same font size.
      const currentSize=parseFloat(getComputedStyle(siteTitle).fontSize);
      const renderedWidth=Array.from(siteTitle.querySelectorAll('.wordmark-mobility,.wordmark-map,.wordmark-nyc')).reduce((sum,part)=>
        sum+part.getBoundingClientRect().width,0);
      if(!renderedWidth)return;
      // Secondary pages use the same overlay footprint without loading a map.
      const viewport=document.documentElement.clientWidth;
      const margin=Math.max(8,Math.min(viewport*.012,16));
      const dashboardWidth=viewport<=600?viewport*.42:Math.min(320,viewport*.4);
      const summaryWidth=Math.min(190,viewport-dashboardWidth-3*margin);
      const left=dashboardBox?dashboardBox.getBoundingClientRect().left:margin;
      // The totals box stays collapsed-size while its backdrop expands.
      const right=summaryBox?summaryBox.getBoundingClientRect().right:dashboardWidth+2*margin+summaryWidth;
      const width=Math.min(right-left,aboutButton.getBoundingClientRect().left-left-16);
      // The former 70%-of-header font cap shortened the title on lower-height
      // screens even when its full line box would fit. Use the actual line ratio.
      const lineRatio=parseFloat(getComputedStyle(siteTitle).lineHeight)/currentSize;
      const size=Math.max(1,Math.min(currentSize*width/renderedWidth,header.clientHeight/lineRatio));
      siteTitle.style.fontSize=size+'px';
      // The creator photo column follows the fitted wordmark, not its initial size.
      for(const column of document.querySelectorAll('.creator-photos')) {
        column.style.width=siteTitle.getBoundingClientRect().width+'px';
      }
    };
    const titleObserver=new ResizeObserver(fitTitle);
    for(const element of [header,dashboardBox,summaryBox,aboutButton])if(element)titleObserver.observe(element);
    fitTitle();
    document.fonts.ready.then(fitTitle);
  }
})();
