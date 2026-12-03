import React, { useEffect, useRef, useState, useMemo, useCallback } from "react";
import { ForceGraph2D, ForceGraph3D } from 'react-force-graph';
import { forceCollide } from "d3-force";
import TagsManager from './Components/TagsManager'
import SearchBar from './Components/SearchBar'
import './App.css';

// Obsidian graph-view look
const BACKGROUND = "#1e1e1e"
const ACCENT = "#a88bfa"        // hovered / selected node and its links
const LINK = "rgba(140, 140, 140, 0.16)"
const LINK_DIMMED = "rgba(140, 140, 140, 0.03)"
const LABEL = "#dcddde"
const DIMMED_ALPHA = 0.12

// Node size grows gently with the number of connections, like Obsidian
const nodeRadius = node => 1.5 + Math.sqrt(node.val || 0) * 0.7
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
const endId = end => (typeof end === "object" ? end.id : end)

const colorPicker = (tag) => {
  switch (tag) {
    case "mistborn": return "#d26407"
    case "mistborn era 1": return "#c93814"
    case "mistborn era 2": return "#ff6c36"
    case "stormlight archive": return "#3b6fff"
    case "white sand": return "#f2ff9c"
    case "elantris": return "#c4b20a"
    case "emperor's soul": return "#d0306a"
    case "reckoners": return "#9cfff0"
    case "first of the sun": return "#04c75c"
    case "threnody": return "#3d8fbf"
    case "legion": return "#e0409a"
    case "skyward": return "#5a6bd8"
    case "rithmatist": return "#c400b4"
    case "warbreaker": return "#9a9a9a"
    case "cosmere": return "#7d5ba6"
    case "brandon sanderson": return "#8f5acc"
    case "dark one": return "#6b6b6b"
    case "alcatraz": return "#a5728f"
    default: return "#b3b3b3"
  }
}

const nodesData = require('./nodesData.json');
const linksData = require('./linksData.json');

// Neighbours, sizes and colours are computed once
const byId = new Map(nodesData.map(node => [node.id, node]))
nodesData.forEach(node => { node.neighbors = [] })
linksData.forEach(link => {
  const a = byId.get(link.source)
  const b = byId.get(link.target)
  if (!a || !b) return
  !a.neighbors.includes(b.id) && a.neighbors.push(b.id)
  !b.neighbors.includes(a.id) && b.neighbors.push(a.id)
})
nodesData.forEach(node => {
  node.val = node.neighbors.length
  if (node.tags.mainTag === "mistborn") {
    const era1 = node.tags.bookTags.includes("mistborn era 1")
    const era2 = node.tags.bookTags.includes("mistborn era 2")
    if (era1 && !era2) node.tags.mainTag = "mistborn era 1"
    else if (era2 && !era1) node.tags.mainTag = "mistborn era 2"
  }
  node.color = colorPicker(node.tags.mainTag)
})

function App() {
  const graphRef = useRef();
  const [hiddenTags, setHiddenTags] = useState([""]);
  const [hoverNode, setHoverNode] = useState(null)      // node under the pointer
  const [selectedNode, setSelectedNode] = useState(null) // node pinned by a click
  const [threeD, setThreeD] = useState(false)
  const [showAllLinks, setShowAllLinks] = useState(true)

  // The node in focus: a click pins it, otherwise whatever is hovered
  const focusId = selectedNode || hoverNode
  const focusSet = useMemo(() => {
    const node = focusId && byId.get(focusId)
    return node ? new Set([node.id, ...node.neighbors]) : null
  }, [focusId])

  const graphData = useMemo(() => {
    const visible = nodesData.filter(node => !hiddenTags.includes(node.tags.mainTag))
    const ids = new Set(visible.map(node => node.id))
    return {
      // Big nodes first, so small ones are drawn last (on top) in the hover canvas
      nodes: visible.sort((a, b) => b.val - a.val),
      links: linksData
        .filter(link => ids.has(endId(link.source)) && ids.has(endId(link.target))),
    }
  }, [hiddenTags])

  useEffect(() => {
    const graph = graphRef.current
    if (!graph) return
    graph.d3Force('charge').strength(-60).distanceMax(600)
    graph.d3Force('link').distance(30)
    graph.d3Force('collide', forceCollide(node => nodeRadius(node) + 2))
    graph.d3ReheatSimulation()
    // Frame the whole graph once the first layout has settled a bit
    const timer = setTimeout(() => graphRef.current && graphRef.current.zoomToFit(600, 60), 1500)
    return () => clearTimeout(timer)
  }, [threeD])

  const focusOn = useCallback((id) => {
    const node = byId.get(id)
    if (!node) return
    setSelectedNode(id)
    if (!threeD && graphRef.current && node.x !== undefined) {
      graphRef.current.centerAt(node.x, node.y, 800)
      graphRef.current.zoom(3, 800)
    }
  }, [threeD])

  const handleClick = useCallback((node) => {
    setSelectedNode(current => (current === node.id ? null : node.id))
  }, [])

  const touchesFocus = useCallback(link =>
    focusId != null && (endId(link.source) === focusId || endId(link.target) === focusId),
  [focusId])

  const paintNode = useCallback((node, ctx, scale) => {
    const r = nodeRadius(node)
    const inFocus = !focusSet || focusSet.has(node.id)

    ctx.globalAlpha = inFocus ? 1 : DIMMED_ALPHA
    ctx.fillStyle = node.id === focusId ? ACCENT : node.color
    ctx.beginPath()
    ctx.arc(node.x, node.y, r, 0, 2 * Math.PI, false)
    ctx.fill()

    // Labels fade in as you zoom (big hubs earlier). In focus mode the focused node is
    // always labelled and its neighbours follow the zoom rule; the rest stay unlabelled.
    const zoomAlpha = Math.max(clamp((scale - 1.4) / 1.2, 0, 1), clamp((r * scale - 9) / 6, 0, 1))
    let labelAlpha = zoomAlpha
    if (node.id === focusId) labelAlpha = 1
    else if (focusSet) labelAlpha = inFocus ? zoomAlpha : 0
    if (labelAlpha > 0.02) {
      const fontSize = 12 / scale
      ctx.globalAlpha = labelAlpha
      ctx.font = `${fontSize}px -apple-system, "Segoe UI", sans-serif`
      ctx.textAlign = "center"
      ctx.textBaseline = "top"
      ctx.fillStyle = LABEL
      ctx.fillText(node.name, node.x, node.y + r + 3 / scale)
    }
    ctx.globalAlpha = 1
  }, [focusId, focusSet])

  // Hover is detected by colour on a hidden canvas: keep at least 1.5 screen px
  // so tiny nodes are not antialiased away.
  const paintPointerArea = useCallback((node, color, ctx, scale) => {
    ctx.fillStyle = color
    ctx.beginPath()
    ctx.arc(node.x, node.y, Math.max(nodeRadius(node), 1.5 / scale), 0, 2 * Math.PI, false)
    ctx.fill()
  }, [])

  const linkVisibility = useCallback(link => showAllLinks || touchesFocus(link), [showAllLinks, touchesFocus])
  const linkColor = useCallback(link => touchesFocus(link) ? ACCENT : (focusSet ? LINK_DIMMED : LINK), [touchesFocus, focusSet])
  const linkWidth = useCallback(link => touchesFocus(link) ? 1.2 : 0.5, [touchesFocus])

  const common = {
    ref: graphRef,
    graphData,
    backgroundColor: BACKGROUND,
    nodeLabel: () => "",
    onNodeHover: node => setHoverNode(node ? node.id : null),
    onNodeClick: handleClick,
    onNodeRightClick: node => window.open(node.url),
    onBackgroundClick: () => setSelectedNode(null),
    linkVisibility,
    linkColor,
    linkWidth,
  }

  return (
    <div style={{ background: BACKGROUND }}>
      <SearchBar data={graphData} handleClick={focusOn}></SearchBar>
      <TagsManager
        threeD={threeD}
        setThreeD={setThreeD}
        colorPicker={colorPicker}
        hiddenTags={hiddenTags}
        setHiddenTags={setHiddenTags}
        setToggelLinks={setShowAllLinks}
        toggelLinks={showAllLinks}
      ></TagsManager>

      {threeD ?
        <ForceGraph3D
          {...common}
          nodeRelSize={2}
          nodeColor={node => (node.id === focusId ? ACCENT : node.color)}
          nodeOpacity={0.9}
          warmupTicks={100}
          cooldownTicks={0}
          enableNodeDrag={false}
          linkOpacity={0.25}
        />
      :
        <ForceGraph2D
          {...common}
          nodeCanvasObjectMode={() => 'replace'}
          nodeCanvasObject={paintNode}
          nodePointerAreaPaint={paintPointerArea}
          // Links are not hoverable: skipping their hit area keeps the hover canvas
          // from repainting 52k thick lines every 800 ms (it froze the page).
          linkPointerAreaPaint={() => {}}
          warmupTicks={200}
          cooldownTime={6000}
          d3VelocityDecay={0.35}
          minZoom={0.05}
          maxZoom={12}
        />
      }
    </div>
  );
}

export default App;
