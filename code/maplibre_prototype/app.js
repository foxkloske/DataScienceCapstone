/* All assets are local; analytical tooltip data loads after the map is usable. */
(async function () {
  const status = document.getElementById('status');
  const corridorInfo=document.querySelector('.corridor-info-button');
  const legendExplanation=document.getElementById('legend-explanation');
  if(corridorInfo&&legendExplanation) {
    const originalExplanation=legendExplanation.textContent;
    let showingCorridor=false;
    const showCorridorExplanation=()=>{
      if(showingCorridor)return;
      // Reserve the original paragraph height before replacing its text. This
      // keeps the grid gaps, legend and hover target stationary.
      legendExplanation.style.height=legendExplanation.getBoundingClientRect().height+'px';
      showingCorridor=true;
      legendExplanation.textContent='A corridor represents a NYC highway, tunnel, or bridge. I identified 54 for this project.';
      legendExplanation.classList.add('is-corridor-explanation');
    };
    const restoreExplanation=()=>{
      showingCorridor=false;
      legendExplanation.textContent=originalExplanation;
      legendExplanation.classList.remove('is-corridor-explanation');
      legendExplanation.style.height='';
    };
    corridorInfo.addEventListener('mouseenter',showCorridorExplanation);
    corridorInfo.addEventListener('mouseleave',restoreExplanation);
    corridorInfo.addEventListener('focus',showCorridorExplanation);
    corridorInfo.addEventListener('blur',restoreExplanation);
  }
  const config = await fetch('assets/config.json').then(r => {
    if (!r.ok) throw new Error('Could not load prototype configuration');
    return r.json();
  });
  const protocol = new pmtiles.Protocol();
  maplibregl.addProtocol('pmtiles', protocol.tile);
  const archive = new URL('assets/nyc.pmtiles', location.href).href;
  const width = ['match', ['get', 'Carto_Display_Level'], '10', 2.5, '20', 1.75, '30', 1.5, 1];
  const source = {type:'vector', url:'pmtiles://' + archive, attribution:'NYC Department of City Planning; NYC Open Data'};
  const container = document.getElementById('map');
  const [[navWest, navSouth], [navEast, navNorth]] = config.navigationBounds;
  const navX = [(navWest + 180) / 360, (navEast + 180) / 360];
  const navY = [mercatorY(navNorth), mercatorY(navSouth)];
  // Allow western features to move right past the dashboard, at every zoom.
  // Cache the responsive panel footprint instead of measuring on each pan.
  let dashboardInset=0;
  const dashboard=document.querySelector('.dashboard-panel');
  function measureDashboard() {
    if(!dashboard)return;
    const bounds=dashboard.getBoundingClientRect();
    dashboardInset=bounds.right+bounds.left;
  }
  measureDashboard();
  if(dashboard)new ResizeObserver(measureDashboard).observe(dashboard);
  function latitudeFromY(y) {return Math.atan(Math.sinh(Math.PI*(1-2*y)))*180/Math.PI;}
  function clamp(value, minimum, maximum) {return Math.max(minimum, Math.min(maximum, value));}
  function constrainAxis(value, minimum, maximum, halfViewport) {
    // Leaflet allows the viewport to be wider than maxBounds at far zooms.
    // In that case lock this axis to the bounds center, rather than zooming in.
    return maximum-minimum <= 2*halfViewport ? (minimum+maximum)/2 :
      clamp(value, minimum+halfViewport, maximum-halfViewport);
  }
  function clampNavigationCamera(next) {
    const worldSize = 512 * 2**next.zoom;
    const halfWidth=container.clientWidth/(2*worldSize);
    const narrowBounds=navX[1]-navX[0]<=2*halfWidth;
    const minimumX=narrowBounds?(navX[0]+navX[1])/2:navX[0]+halfWidth;
    const maximumX=narrowBounds?(navX[0]+navX[1])/2:navX[1]-halfWidth;
    const x=clamp((next.center.lng+180)/360, minimumX-dashboardInset/worldSize, maximumX);
    const y = constrainAxis(mercatorY(next.center.lat), navY[0], navY[1], container.clientHeight/(2*worldSize));
    // Public MapLibre camera hook: constrain pan, never add a zoom restriction.
    return {center:new maplibregl.LngLat(x*360-180, latitudeFromY(y))};
  }
  const map = new maplibregl.Map({
    container:'map', center:[-73.94,40.71], zoom:10, bearing:0, pitch:0,
    transformCameraUpdate:clampNavigationCamera, maxPitch:0, renderWorldCopies:false,
    scrollZoom:false, doubleClickZoom:false, touchZoomRotate:false,
    dragRotate:false, touchPitch:false, attributionControl:false,
    style:{version:8, sources:{nyc:source}, layers:[
      {id:'water',type:'background',paint:{'background-color':'#b8e2f4'}},
      {id:'boroughs',source:'nyc','source-layer':'borough_land',type:'fill',paint:{'fill-color':'#DCDDD3','fill-opacity':1,'fill-antialias':false}},
      {id:'lion-background',source:'nyc','source-layer':'lion_background',type:'line',layout:{'line-cap':'round','line-join':'round'},paint:{'line-color':'#c8c8c8','line-width':1,'line-opacity':.65}},
      {id:'streets',source:'nyc','source-layer':'roadways',type:'line',filter:['==',['get','AnalysisUnitType'],'GenericID'],layout:{'line-cap':'round','line-join':'round'},paint:{'line-color':['coalesce',['feature-state','CrashColor'],'#999999'],'line-width':width,'line-opacity':.75}},
      {id:'corridors',source:'nyc','source-layer':'roadways',type:'line',filter:['==',['get','AnalysisUnitType'],'CorridorID'],layout:{'line-cap':'round','line-join':'round'},paint:{'line-color':['coalesce',['feature-state','CrashColor'],'#999999'],'line-width':width,'line-opacity':.75}},
      {id:'intersections',source:'nyc','source-layer':'intersections',type:'circle',layout:{visibility:'none'},paint:{'circle-color':['coalesce',['feature-state','CrashColor'],'#999999'],'circle-radius':0,'circle-opacity':1,'circle-stroke-width':0}}
    ]}
  });
  window.prototypeMap = map;
  map.touchZoomRotate.disableRotation();
  // NYC DCP / NYC Open Data acknowledgments remain in source.attribution above
  // for the future About section; retain applicable attribution when publishing.
  // Match Leaflet's fitted geographic scale: Leaflet uses a 256px world tile,
  // MapLibre uses 512px. Keep the original scale reference and initial offset +2.
  function mercatorY(lat) {const s = Math.sin(lat*Math.PI/180); return .5-Math.log((1+s)/(1-s))/(4*Math.PI);}
  const [[west,south],[east,north]] = config.fitBounds;
  const rect = map.getContainer().getBoundingClientRect();
  const spanX = (east-west)/360, spanY = mercatorY(south)-mercatorY(north);
  const leafletMinimum = Math.floor(Math.log2(Math.min(rect.width/(256*spanX),rect.height/(256*spanY))));
  // Retain the original minimum as a reference for intersection sizing,
  // but omit its farthest stop from the available navigation levels.
  const minimumZoom = leafletMinimum-1;
  const zoomLevels = Array.from({length:5}, (_,index) => minimumZoom+index+1);
  const centerY = (mercatorY(north)+mercatorY(south))/2;
  const centerLat = latitudeFromY(centerY);
  map.setMinZoom(zoomLevels[0]); map.setMaxZoom(zoomLevels[zoomLevels.length-1]);
  map.jumpTo({center:[(west+east)/2,centerLat],zoom:minimumZoom+2});
  let selectedLevel = 1; // Same initial scale, now the second of five stops.
  const zoomButtons = [];
  function updateZoomButtons() {
    zoomButtons.forEach(({button, direction}) => {
      button.disabled = direction>0 ? selectedLevel===zoomLevels.length-1 : selectedLevel===0;
      button.setAttribute('aria-disabled', String(button.disabled));
    });
  }
  function stepZoom(direction, around) {
    const target = clamp(selectedLevel+direction, 0, zoomLevels.length-1);
    if (target===selectedLevel) return;
    selectedLevel = target;
    updateZoomButtons();
    // The chosen endpoint is always discrete. Intermediate zoom values exist
    // only during this short animation, never as wheel-driven free zoom.
    const options = {zoom:zoomLevels[target], duration:260, easing:t=>t*(2-t)};
    if (around) options.around = around;
    map.easeTo(options);
  }
  // Use MapLibre's existing button appearance with the same discrete controller,
  // including during an animation (native zoomIn adds to a fractional zoom).
  const zoomControl = {
    onAdd() {
      const group = document.createElement('div');
      group.className = 'maplibregl-ctrl maplibregl-ctrl-group';
      for (const [direction, name] of [[1,'in'],[-1,'out']]) {
        const button = document.createElement('button');
        button.type='button';button.className='maplibregl-ctrl-zoom-'+name;
        button.title='Zoom '+name;button.setAttribute('aria-label',button.title);
        const icon=document.createElement('span');
        icon.className='maplibregl-ctrl-icon';icon.setAttribute('aria-hidden','true');
        button.appendChild(icon);button.addEventListener('click',()=>stepZoom(direction));
        zoomButtons.push({button,direction});group.appendChild(button);
      }
      group.addEventListener('dblclick',event=>event.stopPropagation());
      this.element=group;updateZoomButtons();return group;
    },
    onRemove() {this.element.remove();}
  };
  map.addControl(zoomControl,'bottom-right');

  // Recognize a new gesture from a short pause or a fresh pulse after decay.
  // Momentum keeps falling, so it cannot repeatedly unlock the zoom controller.
  // No timer or pointer movement is needed to rearm consecutive scrolls.
  const gestureIdleMs = 140, wheelThresholdPx = 12;
  let gestureTaken=false, accumulatedWheel=0, lastWheel=0;
  let wheelDirection=0, peakDelta=0, tailDelta=0;
  const canvasContainer = map.getCanvasContainer();
  canvasContainer.addEventListener('wheel', event => {
    event.preventDefault();
    // Ignore horizontal/no-op events before updating the vertical gesture state.
    if (!event.deltaY || Math.abs(event.deltaX)>Math.abs(event.deltaY)) return;
    const scale=event.deltaMode===1 ? 16 : event.deltaMode===2 ? container.clientHeight : 1;
    const delta=event.deltaY*scale, magnitude=Math.abs(delta), direction=Math.sign(delta);
    const now=performance.now();
    const quiet=now-lastWheel>gestureIdleMs;
    const reversed=gestureTaken && direction!==wheelDirection && magnitude>=6;
    const freshPulse=gestureTaken && tailDelta<=peakDelta*.35 &&
      magnitude>=Math.max(6,tailDelta*3);
    if (quiet || reversed || freshPulse) {
      gestureTaken=false;accumulatedWheel=0;peakDelta=0;tailDelta=magnitude;
      wheelDirection=direction;
    }
    lastWheel=now;
    // Reset the tail reference on a rising peak: acceleration at the start of
    // ONE gesture must not be mistaken for momentum followed by a new gesture.
    if (magnitude>peakDelta) {peakDelta=magnitude;tailDelta=magnitude;}
    else tailDelta=Math.min(tailDelta,magnitude);
    if (gestureTaken) return;
    if (direction!==wheelDirection) {accumulatedWheel=0;wheelDirection=direction;}
    accumulatedWheel+=delta;
    if (Math.abs(accumulatedWheel)<wheelThresholdPx) return;
    gestureTaken=true;
    const rect=canvasContainer.getBoundingClientRect();
    stepZoom(accumulatedWheel<0?1:-1, map.unproject([event.clientX-rect.left,event.clientY-rect.top]));
  }, {passive:false});

  // Keep other zoom inputs on those same five endpoints, without a zoomend snap.
  map.on('dblclick',event=>{event.preventDefault();stepZoom(event.originalEvent.shiftKey?-1:1,event.lngLat);});
  canvasContainer.addEventListener('keydown', event => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (!['+','=','-','_'].includes(event.key)) return;
    event.preventDefault();event.stopImmediatePropagation();
    stepZoom(event.key==='-' || event.key==='_' ? -1 : 1);
  }, true);
  // Two-finger touchscreen pinch also takes one step; single-finger drag remains
  // native. Mac trackpad pinch emits ctrl+wheel and uses the wheel handler above.
  let pinchStart=0, pinchTaken=false;
  function touchDistance(touches) {return Math.hypot(touches[0].clientX-touches[1].clientX,touches[0].clientY-touches[1].clientY);}
  canvasContainer.addEventListener('touchstart',event=>{
    if(event.touches.length===2){pinchStart=touchDistance(event.touches);pinchTaken=false;}
  },{passive:true});
  canvasContainer.addEventListener('touchmove',event=>{
    if(event.touches.length!==2 || !pinchStart)return;
    event.preventDefault();
    const ratio=touchDistance(event.touches)/pinchStart;
    if(!pinchTaken && (ratio>1.08 || ratio<1/1.08)) {
      pinchTaken=true;stepZoom(ratio>1?1:-1);
    }
  },{passive:false});
  canvasContainer.addEventListener('touchend',event=>{
    if(event.touches.length<2){pinchStart=0;pinchTaken=false;}
  },{passive:true});
  let lastIntersectionRadius, lastIntersectionVisibility;
  function intersectionStyle() {
    const offset=map.getZoom()-minimumZoom;
    const radius=offset>=5-.001?3:offset>=4-.001?2:offset>=3-.001?1:0;
    const visibility=radius?'visible':'none';
    if(visibility==='visible'&&lastIntersectionVisibility!=='visible') {
      applyFeatureColors(['intersections']); // Warm loaded nodes before exposing them.
    }
    if(visibility!==lastIntersectionVisibility) {
      map.setLayoutProperty('intersections','visibility',visibility);
      lastIntersectionVisibility=visibility;
    }
    if(radius!==lastIntersectionRadius) {
      map.setPaintProperty('intersections','circle-radius',radius);
      lastIntersectionRadius=radius;
    }
  }
  map.on('load', () => {intersectionStyle();status.textContent='Viewport vector tiles · GPU rendering';document.title='NYC Mobility Frictions — ready';});
  map.on('zoom', () => {if(map.getLayer('intersections'))intersectionStyle();});
  map.on('error', event => {console.error(event.error);status.textContent='Map error: '+(event.error?.message||'see browser console');document.title='Map error — '+(event.error?.message||'unknown');});
  // One shared hover popup; each period lookup is fetched once AFTER
  // the map is usable. It never blocks viewport tile loading or the first view.
  const tooltip = new maplibregl.Popup({closeButton:false,closeOnClick:false,
    closeOnMove:false,focusAfterOpen:false,offset:10,maxWidth:'none',className:'analytical-tooltip'});
  const streetParking = [
    ['ParkingDoubleParking','Double parking'],['ParkingTrafficObstruction','Traffic obstruction'],
    ['ParkingBikeLaneObstruction','Bike lane obstruction'],['ParkingSidewalkObstruction','Sidewalk obstruction']
  ];
  const nodeParking = [['ParkingCrosswalkObstruction','Crosswalk obstruction'],
    ['ParkingIntersectionObstruction','Intersection obstruction']];
  const serviceCategories = [
    ['ServiceStreetCondition','Street condition'],['ServiceLighting','Street lighting'],
    ['ServiceSignals','Traffic signals'],['ServiceSidewalk','Sidewalk condition'],
    ['ServiceCurb','Curb condition'],['ServiceSnow','Snow and ice'],
    ['ServiceStreetSigns','Street signage'],['ServiceHighway','Highway condition'],
    ['ServiceHighwaySigns','Highway signage'],['ServiceBridge','Bridge condition'],['ServiceTunnel','Tunnel condition']
  ];
  const tooltipFormats = {
    GenericID:{fields:[['Street','Street:'],['SAFStreetName','Alternate name:'],['GenericID','GenericID:'],
      ['CrashCount','Assigned crashes:'],['CrashPercentileLabel','Street percentile:']],parking:streetParking},
    CorridorID:{fields:[['CorridorName','Corridor:'],['CorridorID','CorridorID:'],
      ['CrashCount','Assigned crashes:'],['CrashPercentileLabel','Corridor percentile:']],parking:[]},
    NODEID:{fields:[['NODEID','Node ID:'],['IntersectingStreets','Intersecting streets:'],
      ['CrashCount','Assigned crashes:'],['CrashPercentileLabel','Intersection percentile:']],parking:nodeParking}
  };
  let lookupTables, activeYear=null, selectedYear=2020, periodRequest=0, pendingPeriod;
  const periodCache=new Map();
  const yearSlider=document.getElementById('start-year');
  const periodOutput=document.getElementById('selected-period');
  const periodStatus=document.getElementById('period-status');
  const periodControl=document.getElementById('period-control');
  // RTL reverses native fill; mirror its numeric value to retain calendar order.
  function sliderYear() {return Number(yearSlider.min)+Number(yearSlider.max)-Number(yearSlider.value);}
  function previewPeriod() {
    const year=sliderYear();
    periodOutput.textContent=year+'–2026';
    yearSlider.setAttribute('aria-valuetext',year+' through 2026');
  }
  yearSlider.addEventListener('input',previewPeriod);
  // Native left/right keys already follow the RTL visual direction. Preserve
  // the original calendar meaning for the other standard range commands.
  yearSlider.addEventListener('keydown',event=>{
    const current=sliderYear();
    const next={Home:2020,End:2026,ArrowUp:current+1,ArrowDown:current-1,
      PageUp:current+1,PageDown:current-1}[event.key];
    if(next===undefined)return;
    event.preventDefault();
    const year=Math.max(2020,Math.min(2026,next));
    if(year===current)return;
    yearSlider.value=String(4046-year);
    yearSlider.dispatchEvent(new Event('input',{bubbles:true}));
    yearSlider.dispatchEvent(new Event('change',{bubbles:true}));
  });
  // Native change fires on release/keyboard selection; input only previews.
  yearSlider.addEventListener('change',()=>selectPeriod(sliderYear()));
  // Cache all three lookup colors per feature for the active period. Switching
  // datasets changes only three paint expressions, never geometry or tiles.
  let selectedDataset='Crash', colorFrame=0, colorTimer=0, colorDirty=true;
  let citywideTotals, assignmentRateTotals;
  const countFormatter=new Intl.NumberFormat('en-US');
  const totalBox=document.querySelector('.summary-count');
  const summaryInfo=totalBox.querySelector('.summary-info-button');
  const summaryExplanation=document.getElementById('summary-explanation');
  const explanationText=document.getElementById('summary-explanation-text');
  function fitSummaryExplanation() {
    const style=getComputedStyle(summaryExplanation);
    const available=summaryExplanation.clientHeight-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom);
    let size=12;explanationText.style.fontSize=size+'px';
    while(size>8&&explanationText.getBoundingClientRect().height>available) {
      size-=.25;explanationText.style.fontSize=size+'px';
    }
  }
  function expandSummary(expanded) {
    totalBox.classList.toggle('is-expanded',expanded);
    summaryInfo.setAttribute('aria-expanded',String(expanded));
    summaryExplanation.setAttribute('aria-hidden',String(!expanded));
  }
  summaryInfo.addEventListener('pointerenter',()=>expandSummary(true));
  summaryInfo.addEventListener('focus',()=>expandSummary(true));
  summaryInfo.addEventListener('click',()=>expandSummary(true));
  totalBox.addEventListener('pointerleave',()=>expandSummary(false));
  totalBox.addEventListener('focusout',event=>{
    if(!totalBox.contains(event.relatedTarget))expandSummary(false);
  });
  summaryInfo.addEventListener('keydown',event=>{
    if(event.key==='Escape'){expandSummary(false);event.preventDefault();}
  });

  const summaryMeasure=document.createElement('canvas').getContext('2d');
  function fitSummaryContents() {
    const style=getComputedStyle(totalBox);
    const available=totalBox.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
    if(available<=0)return;
    const label=document.getElementById('summary-label');
    totalBox.style.setProperty('--summary-label-size','12px');
    const labelScale=Math.max(0,Math.min(1,(available-23)/label.getBoundingClientRect().width));
    totalBox.style.setProperty('--summary-label-size',12*labelScale+'px');
    totalBox.style.setProperty('--summary-icon-gap','5px');
    summaryMeasure.font='400 32px Calibri, "Segoe UI", Arial, sans-serif';
    const numberWidth=summaryMeasure.measureText(document.getElementById('summary-total').textContent).width;
    totalBox.style.setProperty('--summary-number-size',32*Math.min(1,available/Math.max(1,numberWidth))+'px');
    fitSummaryExplanation();
  }
  new ResizeObserver(fitSummaryContents).observe(totalBox);
  document.fonts.ready.then(fitSummaryContents);
  function updateSummaryCount() {
    const label={Crash:'crashes',Parking:'violations',Service:'complaints'}[selectedDataset];
    const assignedLabel=document.createElement('em');assignedLabel.textContent='assigned';
    document.getElementById('summary-label').replaceChildren('Total ',assignedLabel,' '+label);
    const value=citywideTotals?.[activeYear]?.[selectedDataset];
    document.getElementById('summary-total').textContent=value===undefined?'—':countFormatter.format(value);
    const datasetKey={Crash:'crashes',Parking:'parking',Service:'311'}[selectedDataset];
    const rate=assignmentRateTotals?.periods[activeYear]?.[datasetKey];
    const templates={
      Crash:'Data is sourced from the NYPD’s Motor Vehicle Collisions dataset via NYC Open Data. Of the reported crashes, I was able to geographically assign {percentage}%.',
      Parking:'Data is sourced from NYC Open Data’s Parking Violations Issued datasets. Of the selected violations, I was able to geographically assign {percentage}%.',
      Service:'Data is sourced from NYC Open Data’s 311 Service Requests dataset. Of the selected complaints, I was able to geographically assign {percentage}%.'
    };
    // Never pair a rate with a different period or a mismatched displayed total.
    explanationText.textContent=rate&&rate.assigned===value&&rate.observations>0?
      templates[selectedDataset].replace('{percentage}',(100*rate.assigned/rate.observations).toFixed(1)):'';
    fitSummaryContents();
  }
  fetch('assets/assignment-rate-totals.json').then(response=>{
    if(!response.ok)throw new Error('Assignment-rate totals could not be loaded');
    return response.json();
  }).then(totals=>{assignmentRateTotals=totals;updateSummaryCount();}).catch(error=>console.error(error));
  // Small precomputed manifest only: never sum geometry pieces/rendered features.
  fetch('assets/period-lookups-manifest.json').then(response=>{
    if(!response.ok)throw new Error('Citywide totals could not be loaded');
    return response.json();
  }).then(manifest=>{
    citywideTotals={};
    for(const [year,period] of Object.entries(manifest.periods)) {
      citywideTotals[year]={};
      for(const [dataset,key] of [['Crash','crashes'],['Parking','parking'],['Service','311']]) {
        citywideTotals[year][dataset]=Object.values(period.datasets[key]).reduce((sum,unit)=>sum+unit.total,0);
      }
    }
    updateSummaryCount();
  }).catch(error=>{console.error(error);document.getElementById('summary-total').textContent='—';});

  function updateDatasetLegend() {
    const name={Crash:'Motor Vehicle Crashes',Parking:'Parking Violations',Service:'311 Complaints'}[selectedDataset];
    document.querySelector('.legend').setAttribute('aria-label',name+' color legend');
  }
  updateDatasetLegend();
  const fieldIndices={};
  function applyDatasetColors() {
    if(!map.getLayer('streets'))return;
    const expression=['case',['==',['feature-state','AnalyticalPeriod'],String(activeYear)],
      ['coalesce',['feature-state',selectedDataset+'Color'],'#999999'],'#999999'];
    map.setPaintProperty('streets','line-color',expression);
    map.setPaintProperty('corridors','line-color',selectedDataset==='Parking'?'#999999':expression);
    map.setPaintProperty('intersections','circle-color',['case',
      ['==',['feature-state','AnalyticalPeriod'],String(activeYear)],
      ['coalesce',['feature-state',selectedDataset+'Color'],'rgba(0,0,0,0)'],'rgba(0,0,0,0)']);
  }
  function populateFeatureColors() {
    colorFrame=0;
    if(!lookupTables||!mapReady)return;
    clearTimeout(colorTimer);colorTimer=0;colorDirty=false;
    const layers=lastIntersectionVisibility==='visible'?['roadways','intersections']:['roadways'];
    return applyFeatureColors(layers);
  }
  function applyFeatureColors(sourceLayers) {
    if(!lookupTables||!mapReady)return 0;
    let updated=0;
    for(const sourceLayer of sourceLayers) {
      const seen=new Set(); // A feature may occur in several loaded tile fragments.
      for(const feature of map.querySourceFeatures('nyc',{sourceLayer})) {
        const id=feature.id;
        if(id==null||seen.has(id))continue;
        seen.add(id);
        // Native state is authoritative: an ID seen previously may now belong
        // to a tile restored from cache, or its state may have been discarded.
        const target={source:'nyc',sourceLayer,id};
        const current=map.getFeatureState(target);
        if(current.AnalyticalPeriod===String(activeYear)&&
          ['CrashColor','ParkingColor','ServiceColor'].every(key=>current[key]!==undefined))continue;
        const properties=feature.properties;
        const identifier=sourceLayer==='intersections'?'NODEID':
          properties.AnalysisUnitType==='CorridorID'?'CorridorID':'GenericID';
        const key=identifier==='CorridorID'?String(properties.CorridorID):
          identifier==='GenericID'&&(!properties.GenericID||Number(properties.GenericID)<=0)?
          'missing:'+String(properties.SegmentID??'').trim():String(Number(properties[identifier]));
        const table=lookupTables[identifier],record=table?.rows[key];
        const indices=fieldIndices[identifier]??=Object.fromEntries(table.fields.map((name,i)=>[name,i]));
        const state={AnalyticalPeriod:String(activeYear)};
        for(const dataset of ['Crash','Parking','Service']) {
          state[dataset+'Color']=dataset==='Parking'&&identifier==='CorridorID'?'#999999':
            record?record[indices[dataset+'Color']]??'#999999':'#999999';
        }
        map.setFeatureState(target,state);updated++;
      }
    }
    return updated;
  }
  function scheduleFeatureColors(dirty=false) {
    if(dirty===true)colorDirty=true;
    if(!colorDirty||!lookupTables||!mapReady)return;
    // Tile arrivals, moveend and idle share one trailing check. Wait for a
    // settled loaded view; never repeatedly enumerate features during animation.
    clearTimeout(colorTimer);
    colorTimer=setTimeout(()=>{
      colorTimer=0;
      if(!colorDirty||map.isMoving()||!map.isSourceLoaded('nyc'))return;
      if(!colorFrame)colorFrame=requestAnimationFrame(populateFeatureColors);
    },80);
  }
  map.on('sourcedata',event=>{
    // This MapLibre version omits sourceDataType on ordinary tile-load events.
    if(event.sourceId==='nyc') {
      if(lastIntersectionVisibility==='visible')applyFeatureColors(['intersections']);
      scheduleFeatureColors(true);
    }
  });
  // A navigation-end check also covers cached tiles that emit no load event,
  // and verifies native state rather than trusting a persistent ID cache.
  map.on('moveend',()=>scheduleFeatureColors(true));
  // State writes can cause another idle event; it must not start a fresh scan.
  map.on('idle',()=>scheduleFeatureColors());
  map.once('load',()=>{applyDatasetColors();loadLookups();scheduleFeatureColors();});
  document.querySelectorAll('input[name="map-dataset"]').forEach(input=>{
    input.addEventListener('change',()=>{
      if(!input.checked)return;
      selectedDataset=input.value;updateDatasetLegend();applyDatasetColors();updateSummaryCount();
      loadLookups();
      scheduleFeatureColors();
    });
  });

  let pointerInside=false, pointerPoint, activeFeature, activeKey, contentKey;
  let hoverFrame=0, lastQueryPoint, mapReady=false;
  function hideHover() {
    activeFeature=null;activeKey=null;tooltip.remove();map.getCanvas().style.cursor='';
  }
  function lookupIdentity(feature) {
    const properties=feature.properties;
    const identifier=feature.layer.id==='intersections'?'NODEID':feature.layer.id==='corridors'?'CorridorID':'GenericID';
    const key=identifier==='CorridorID'?String(properties.CorridorID):
      identifier==='GenericID'&&(!properties.GenericID||Number(properties.GenericID)<=0)?
      'missing:'+String(properties.SegmentID??'').trim():String(Number(properties[identifier]));
    return {identifier,key,cacheKey:JSON.stringify([identifier,key,identifier==='GenericID'?properties.NameVariant??0:0])};
  }
  function renderHover() {
    if(!lookupTables||!activeFeature||!pointerInside||map.isMoving())return;
    const {identifier,key,cacheKey}=lookupIdentity(activeFeature);
    const table=lookupTables[identifier],record=table?.rows[key];
    if(!record){tooltip.remove();return;}
    if(contentKey!==cacheKey) {
      const properties={...activeFeature.properties};
      table.fields.forEach((field,i)=>{properties[field]=record[i];});
      if(identifier==='GenericID') {
        const names=properties._Names[properties.NameVariant??0];
        properties.Street=names[0];properties.SAFStreetName=names[1];
      }
      const element=document.createElement('table');
      function row(label,value) {
        const tr=document.createElement('tr'),th=document.createElement('th'),td=document.createElement('td');
        th.textContent=label;
        td.textContent=value==null?'':typeof value==='object'?JSON.stringify(value):String(value);
        tr.append(th,td);element.appendChild(tr);
      }
      function section(title,categories) {
        const positive=categories.filter(([field])=>Number(properties[field])>0);
        if(!positive.length)return;
        const tr=document.createElement('tr'),th=document.createElement('th');
        th.colSpan=2;th.textContent=title;tr.appendChild(th);element.appendChild(tr);
        positive.forEach(([field,label])=>row(label+':',properties[field]));
      }
      if(identifier==='GenericID'||identifier==='NODEID'||identifier==='CorridorID') {
        element.className='street-tooltip';
        // All geographic units share the compact layout. Display names never
        // change matching or IDs; corridors omit parking categories.
        function streetLine(text,className='') {
          const tr=document.createElement('tr'),td=document.createElement('td');
          td.textContent=text;td.className=className;tr.appendChild(td);element.appendChild(tr);
        }
        function streetSection(title,categories) {
          const positive=categories.filter(([field])=>Number(properties[field])>0);
          if(!positive.length)return;
          const prefix=title==='Parking Violations'?'Parking':'Service';
          const value=String(properties[prefix+'PercentileLabel']);
          const number=Number(value),lastTwo=number%100,last=number%10;
          const suffix=!Number.isInteger(number)||(lastTwo>=11&&lastTwo<=13)?'th':last===1?'st':last===2?'nd':last===3?'rd':'th';
          streetLine(title+': '+properties[prefix+'Total']+' ('+value+suffix+' percentile)','street-tooltip-section');
          positive.forEach(([field,label])=>streetLine(label+': '+properties[field],'street-tooltip-item'));
        }
        const label=String(properties.CrashPercentileLabel??'');
        const percentile=Number(label);
        let rank=label;
        if(label.trim()!==''&&Number.isFinite(percentile)) {
          const lastTwo=percentile%100,last=percentile%10;
          const suffix=!Number.isInteger(percentile)||(lastTwo>=11&&lastTwo<=13)?'th':
            last===1?'st':last===2?'nd':last===3?'rd':'th';
          rank=label+suffix+' percentile';
        }
        let geographicName=properties.Street;
        if(identifier==='NODEID') {
          const names=String(properties.IntersectingStreets??'').split(';').map(name=>name.trim()).filter(Boolean);
          // Only terminal street types are optional. Keep them when shortening
          // would collapse different streets at this intersection to one name.
          const shortened=names.map(name=>name.replace(/\s+(?:STREET|ST|AVENUE|AVE|ROAD|RD|BOULEVARD|BLVD|DRIVE|DR|LANE|LN|PLACE|PL|COURT|CT|TERRACE|TER|PARKWAY|PKWY|HIGHWAY|HWY)$/i,'').trim());
          const display=names.map((name,i)=>{
            const base=shortened[i];
            const ambiguous=shortened.some((other,j)=>i!==j&&other.toUpperCase()===base.toUpperCase()&&names[j].toUpperCase()!==name.toUpperCase());
            return (ambiguous?name:base).toLowerCase()
              .replace(/\b[a-z]/g,letter=>letter.toUpperCase())
              .replace(/(\d)(St|Nd|Rd|Th)\b/g,(_,digit,suffix)=>digit+suffix.toLowerCase());
          });
          geographicName=display.join(' & ');
        }
        if(identifier==='CorridorID') {
          geographicName=String(properties.CorridorName??'').toLowerCase()
            .replace(/\b[a-z]/g,letter=>letter.toUpperCase())
            .replace(/(\d)(St|Nd|Rd|Th)\b/g,(_,digit,suffix)=>digit+suffix.toLowerCase());
        }
        streetLine(geographicName,'street-tooltip-name');
        streetLine('Crash Count: '+properties.CrashCount+' ('+rank+')');
        if(identifier!=='CorridorID')streetSection('Parking Violations',identifier==='NODEID'?nodeParking:streetParking);
        streetSection('311 Complaints',serviceCategories);
      } else {
        tooltipFormats[identifier].fields.forEach(([field,label])=>row(label,properties[field]));
        section('Parking violations — FY2020–2027',tooltipFormats[identifier].parking);
        section('311 service requests — 2020 onward',serviceCategories);
      }
      tooltip.setDOMContent(element);contentKey=cacheKey;
    }
    tooltip.setLngLat(map.unproject([pointerPoint.x,pointerPoint.y]));
    if(!tooltip.isOpen())tooltip.addTo(map);
  }
  function selectPeriod(year) {
    selectedYear=year;
    const request=++periodRequest,started=performance.now();
    const cached=periodCache.has(year);
    periodControl.dataset.selectedYear=String(year);
    periodStatus.textContent='';
    periodControl.setAttribute('aria-busy','true');
    if(!cached) {
      const download=fetch('assets/tooltip-lookups-'+year+'-2026.json.gz').then(response=>{
        if(!response.ok)throw new Error('Analytical lookup download failed');
        return response.json(); // Local server supplies Content-Encoding: gzip.
      });
      periodCache.set(year,download);
      download.catch(()=>{if(periodCache.get(year)===download)periodCache.delete(year);});
    }
    const job=periodCache.get(year).then(tables=>{
      // Requests may complete out of order. Cache them, but only commit the
      // latest requested period. Keep old colors/tooltips together while loading.
      if(request!==periodRequest)return;
      const loaded=performance.now();
      hideHover();contentKey=null;lastQueryPoint=null;
      if(colorFrame){cancelAnimationFrame(colorFrame);colorFrame=0;}
      lookupTables=tables;activeYear=year;
      for(const key of Object.keys(fieldIndices))delete fieldIndices[key];
      const recolorStart=performance.now();
      const featuresUpdated=populateFeatureColors()||0;
      applyDatasetColors();updateSummaryCount();
      const recolorMs=performance.now()-recolorStart;
      // State and lookup commit in one JS turn, before the next map paint.
      // Tiles loaded later must match this version before a color is displayed.
      periodControl.dataset.activeYear=String(year);
      periodControl.setAttribute('aria-busy','false');periodStatus.textContent='';
      scheduleHover(true);
      const detail={startYear:year,loadMs:loaded-started,recolorMs,cached,featuresUpdated};
      performance.measure('analytical-period-'+year+'-recolor',{start:recolorStart,end:performance.now()});
      window.dispatchEvent(new CustomEvent('analyticalperiodchange',{detail}));
      return tables;
    }).catch(error=>{
      if(request!==periodRequest)return;
      periodControl.setAttribute('aria-busy','false');
      periodStatus.textContent='Could not load '+year+'–2026.'+(activeYear!==null?' Still displaying '+activeYear+'–2026.':' Please try again.');
      console.error(error);
    });
    pendingPeriod=job;
    return job;
  }
  function loadLookups() {
    if(lookupTables)return Promise.resolve(lookupTables);
    return pendingPeriod||selectPeriod(selectedYear);
  }
  // Query a small box, then retain the original circular hit areas. A box alone
  // would make tiny intersection dots much easier to hit than in Folium.
  const priority={intersections:3,corridors:2,streets:1};
  const roadWidths={'10':2.5,'20':1.75,'30':1.5};
  function lineHit(coordinates,point,radiusSquared) {
    if(!coordinates.length)return false;
    let previous=map.project(coordinates[0]);
    for(let i=1;i<coordinates.length;i++) {
      const next=map.project(coordinates[i]),dx=next.x-previous.x,dy=next.y-previous.y;
      const t=dx||dy?clamp(((point.x-previous.x)*dx+(point.y-previous.y)*dy)/(dx*dx+dy*dy),0,1):0;
      const x=previous.x+t*dx-point.x,y=previous.y+t*dy-point.y;
      if(x*x+y*y<=radiusSquared)return true;
      previous=next;
    }
    return false;
  }
  function featureHit(feature,point,nodeRadius) {
    if(feature.layer.id==='intersections') {
      const projected=map.project(feature.geometry.coordinates);
      return Math.hypot(projected.x-point.x,projected.y-point.y)<=nodeRadius;
    }
    const radius=5.5+(roadWidths[feature.properties.Carto_Display_Level]??1)/2;
    const geometry=feature.geometry;
    return geometry.type==='LineString'?lineHit(geometry.coordinates,point,radius*radius):
      geometry.type==='MultiLineString'&&geometry.coordinates.some(line=>lineHit(line,point,radius*radius));
  }
  function queryHover() {
    hoverFrame=0;
    if(!pointerInside||!mapReady||map.isMoving())return;
    if(lastQueryPoint&&lastQueryPoint.x===pointerPoint.x&&lastQueryPoint.y===pointerPoint.y)return;
    lastQueryPoint={...pointerPoint};
    const nodeRadius=map.getLayoutProperty('intersections','visibility')==='none'?0:
      Number(map.getPaintProperty('intersections','circle-radius'));
    const layers=nodeRadius>0?['intersections','corridors','streets']:['corridors','streets'];
    const point=pointerPoint,radius=6.75;
    // One native, spatially indexed query; no scans through the citywide network.
    const features=map.queryRenderedFeatures([[point.x-radius,point.y-radius],[point.x+radius,point.y+radius]],{layers});
    let best=null,bestPriority=-1,bestOrder=-1;
    for(const feature of features) {
      const rank=priority[feature.layer.id],order=Number(feature.properties.PieceID??feature.id??0);
      if(rank<bestPriority||(rank===bestPriority&&order<=bestOrder))continue;
      if(!featureHit(feature,point,nodeRadius))continue;
      // Stable piece order reproduces the former last-drawn roadway priority,
      // including at tile boundaries where a piece may appear more than once.
      best=feature;bestPriority=rank;bestOrder=order;
    }
    if(!best){hideHover();return;}
    const key=lookupIdentity(best).cacheKey;
    if(key!==activeKey){tooltip.remove();activeFeature=best;activeKey=key;}
    map.getCanvas().style.cursor='pointer';
    if(lookupTables)renderHover();else loadLookups();
  }
  function scheduleHover(force=false) {
    if(force)lastQueryPoint=null;
    if(!hoverFrame&&pointerInside&&mapReady)hoverFrame=requestAnimationFrame(queryHover);
  }
  map.on('mousemove',event=>{pointerInside=true;pointerPoint={x:event.point.x,y:event.point.y};scheduleHover();});
  canvasContainer.addEventListener('mouseleave',()=>{
    pointerInside=false;lastQueryPoint=null;
    if(hoverFrame){cancelAnimationFrame(hoverFrame);hoverFrame=0;}
    hideHover();
  });
  map.on('movestart',()=>{hideHover();lastQueryPoint=null;});
  map.on('moveend',()=>scheduleHover(true));
  map.once('load',()=>{mapReady=true;scheduleHover(true);});
  map.on('idle',()=>scheduleHover(true)); // Recheck once when newly fetched tiles finish.

  new ResizeObserver(() => map.resize()).observe(map.getContainer());
})().catch(error => {document.getElementById('status').textContent=error.message;console.error(error);});
