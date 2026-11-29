(() => {
  "use strict";

  const COLORS = {
    ground: "#eeeee6",
    campusFill: "#eaf0e2",
    campusBorder: "#a5bba2",
    building: "#d9ddd2",
    buildingBorder: "#c6ccc0",
    majorOutline: "#c7cabf",
    minorOutline: "#cdd3c8",
    roadFill: "#fffefa",
    trail: "#aebdae",
    mutedRoad: "#dedfd6",
    label: "#506050",
    blue: "#1465ef",
    red: "#d64757",
    violet: "#7748d7",
    comparison: "#788091",
  };
  const MAJOR_ROADS = new Set([
    "primary", "primary_link", "secondary", "secondary_link", "tertiary",
    "tertiary_link", "trunk", "trunk_link",
  ]);
  const LOCAL_ROADS = new Set(["residential", "service", "living_street", "unclassified", "track"]);
  const METRES_PER_DEGREE = 111195;
  const ROAD_CELL_METRES = 650;
  const OVERVIEW_SCALE = 0.11;
  const MAX_SCALE = 9;
  const FONT_FAMILY = '"Noto Sans KR", "Malgun Gothic", system-ui, sans-serif';

  function trace(path, points, close = false) {
    if (!points.length) return;
    path.moveTo(...points[0]);
    for (let index = 1; index < points.length; index++) path.lineTo(...points[index]);
    if (close) path.closePath();
  }

  function pointBounds(points) {
    const result = [Infinity, Infinity, -Infinity, -Infinity];
    for (const [x, y] of points) {
      result[0] = Math.min(result[0], x);
      result[1] = Math.min(result[1], y);
      result[2] = Math.max(result[2], x);
      result[3] = Math.max(result[3], y);
    }
    return result;
  }

  function clamp(value, minimum, maximum) {
    return Math.min(Math.max(value, minimum), maximum);
  }

  function separation([x1, y1], [x2, y2]) {
    return (x1 - x2) ** 2 + (y1 - y2) ** 2;
  }

  function overlaps([left, top, right, bottom], [minX, minY, maxX, maxY]) {
    return left <= maxX && right >= minX && top <= maxY && bottom >= minY;
  }

  class CampusMap {
    constructor(container, data, { onPick } = {}) {
      this.container = container;
      this.data = data;
      this.onPick = onPick;
      this.scope = "campus";
      this.source = null;
      this.target = null;
      this.shortest = null;
      this.selected = null;
      this.pointers = new Map();
      this.fitMode = "default";
      this.camera = { x: 0, y: 0, scale: 1 };
      this.width = 0;
      this.height = 0;
      const [longitude, latitude] = data.center;
      this.longitude = longitude;
      this.latitude = latitude;
      this.longitudeScale = METRES_PER_DEGREE * Math.cos(latitude * Math.PI / 180);

      const canvas = document.createElement("canvas");
      canvas.className = "walk-map-canvas";
      canvas.tabIndex = 0;
      canvas.setAttribute("aria-label", "보행 경로 지도. 방향키로 이동, 더하기와 빼기로 확대·축소, Enter로 지도 중앙을 선택합니다.");
      canvas.setAttribute("aria-keyshortcuts", "ArrowUp ArrowDown ArrowLeft ArrowRight + - Enter");
      Object.assign(canvas.style, {
        display: "block",
        position: "absolute",
        inset: "0",
        width: "100%",
        height: "100%",
        touchAction: "none",
        outlineOffset: "-3px",
        cursor: "crosshair",
      });
      container.append(canvas);
      this.canvas = canvas;
      this.context = canvas.getContext("2d", { alpha: false });
      this.nodePoints = data.nodes.map(([, lon, lat]) => this.project(lon, lat));
      this.boundaryPoints = (data.boundary || []).map(([lon, lat]) => this.project(lon, lat));
      this.boundary = new Path2D();
      trace(this.boundary, this.boundaryPoints, true);
      this.fullBounds = pointBounds(this.nodePoints);
      this.campusBounds = this.boundaryPoints.length ? pointBounds(this.boundaryPoints) : this.fullBounds;
      this.roadPaths = this.prepareRoads(data.edges);
      this.buildings = new Path2D();
      for (const building of data.buildings || []) {
        if (Array.isArray(building.ring)) trace(this.buildings, building.ring.map(([lon, lat]) => this.project(lon, lat)), true);
      }
      this.landmarks = (data.places || [])
        .filter(place => place.name && Number.isFinite(place.lon) && Number.isFinite(place.lat) && place.category !== "sample")
        .map(place => ({ ...place, point: this.project(place.lon, place.lat) }));

      this.bindInteraction();
      new ResizeObserver(() => this.resize()).observe(container);
      this.resize();
    }

    prepareRoads(edges) {
      const groups = { campus: new Map(), outer: new Map() };
      for (const edge of edges) {
        const [, , , , inside, , highway] = edge;
        const level = MAJOR_ROADS.has(highway) ? "major" : LOCAL_ROADS.has(highway) ? "minor" : "trail";
        const points = this.edgePoints(edge);
        const [left, top, right, bottom] = pointBounds(points);
        const cellColumn = Math.floor((left + right) / (2 * ROAD_CELL_METRES));
        const cellRow = Math.floor((top + bottom) / (2 * ROAD_CELL_METRES));
        const cellId = cellColumn + "," + cellRow;
        const cells = inside ? groups.campus : groups.outer;
        let cell = cells.get(cellId);
        if (!cell) {
          cell = { bounds: [left, top, right, bottom] };
          cells.set(cellId, cell);
        } else {
          cell.bounds[0] = Math.min(left, cell.bounds[0]);
          cell.bounds[1] = Math.min(top, cell.bounds[1]);
          cell.bounds[2] = Math.max(right, cell.bounds[2]);
          cell.bounds[3] = Math.max(bottom, cell.bounds[3]);
        }
        if (!cell[level]) cell[level] = new Path2D();
        trace(cell[level], points);
      }
      return { campus: [...groups.campus.values()], outer: [...groups.outer.values()] };
    }

    edgePoints([from, to, , , , geometry], inRouteOrder = false) {
      const source = this.nodePoints[from];
      const target = this.nodePoints[to];
      if (!(geometry?.length > 1)) return [source, target];
      const points = geometry.map(([lon, lat]) => this.project(lon, lat));
      if (inRouteOrder) {
        const first = points[0];
        const last = points[points.length - 1];
        if (separation(first, target) + separation(last, source) <
            separation(first, source) + separation(last, target)) points.reverse();
      }
      return points;
    }

    project(lon, lat) {
      return [(lon - this.longitude) * this.longitudeScale, (this.latitude - lat) * METRES_PER_DEGREE];
    }

    toWorld(x, y) {
      return [
        this.camera.x + (x - this.width / 2) / this.camera.scale,
        this.camera.y + (y - this.height / 2) / this.camera.scale,
      ];
    }

    toScreen([x, y]) {
      return [
        this.width / 2 + (x - this.camera.x) * this.camera.scale,
        this.height / 2 + (y - this.camera.y) * this.camera.scale,
      ];
    }

    pick(x, y) {
      const [worldX, worldY] = this.toWorld(x, y);
      this.onPick?.({
        lon: this.longitude + worldX / this.longitudeScale,
        lat: this.latitude - worldY / METRES_PER_DEGREE,
      });
    }

    setScope(scope) {
      if (scope !== this.scope) {
        this.scope = scope;
        this.resetView();
      }
    }

    setEndpoints(source, target) {
      this.source = source;
      this.target = target;
      this.requestDraw();
    }

    setRoutes(shortest, selected, { fit = false } = {}) {
      const line = route => {
        if (!route) return null;
        const path = new Path2D();
        const stairs = new Path2D();
        const points = [];
        for (const id of route.edges) {
          const edge = this.data.edges[id];
          if (!edge) continue;
          const segment = this.edgePoints(edge, true);
          if (edge[3]) trace(stairs, segment);
          for (const point of segment) points.push(point);
        }
        if (!points.length) {
          for (const id of route.nodes) points.push(this.nodePoints[id]);
        }
        trace(path, points);
        return { path, stairs, points };
      };
      this.shortest = line(shortest);
      const sameRoute = shortest && selected && shortest.edges.length === selected.edges.length
        && shortest.edges.every((edge, index) => edge === selected.edges[index]);
      this.selected = sameRoute ? this.shortest : line(selected);
      if (fit) this.fitRoutes();
      else this.requestDraw();
    }

    fitBounds([minX, minY, maxX, maxY], { route = false } = {}) {
      if (!this.width || !this.height || !Number.isFinite(minX)) return;
      const margin = route ? 100 : 76;
      const width = Math.max(maxX - minX, route ? 220 : 1);
      const height = Math.max(maxY - minY, route ? 170 : 1);
      this.camera.x = (minX + maxX) / 2;
      this.camera.y = (minY + maxY) / 2;
      this.camera.scale = clamp(Math.min(
        Math.max(this.width - margin, this.width * 0.68) / width,
        Math.max(this.height - margin, this.height * 0.68) / height,
      ), this.minimumScale(), MAX_SCALE);
    }

    resetView() {
      this.fitMode = "default";
      this.fitBounds(this.scope === "full" ? this.fullBounds : this.campusBounds);
      this.requestDraw();
    }

    fitRoutes() {
      const points = [...(this.shortest?.points || []), ...(this.selected?.points || [])];
      if (!points.length) {
        this.resetView();
        return;
      }
      this.fitMode = "routes";
      this.fitBounds(pointBounds(points), { route: true });
      this.requestDraw();
    }

    resize() {
      const { width, height } = this.container.getBoundingClientRect();
      if (!width || !height) return;
      this.width = width;
      this.height = height;
      this.dpr = Math.min(window.devicePixelRatio || 1, 2.5);
      this.canvas.width = Math.round(width * this.dpr);
      this.canvas.height = Math.round(height * this.dpr);
      if (this.fitMode === "routes") this.fitRoutes();
      else if (this.fitMode === "default") this.resetView();
      else this.requestDraw();
    }

    keepCameraInBounds() {
      const [left, top, right, bottom] = this.fullBounds;
      const margin = 300;
      this.camera.x = clamp(this.camera.x, left - margin, right + margin);
      this.camera.y = clamp(this.camera.y, top - margin, bottom + margin);
    }

    minimumScale() {
      // A phone-width viewport must also fit the entire regional graph.
      const [left, top, right, bottom] = this.fullBounds;
      if (!this.width || !this.height) return 0.035;
      return Math.min(
        0.035,
        this.width * 0.68 / Math.max(1, right - left),
        this.height * 0.68 / Math.max(1, bottom - top),
      );
    }

    move(dx, dy) {
      this.camera.x -= dx / this.camera.scale;
      this.camera.y -= dy / this.camera.scale;
      this.keepCameraInBounds();
      this.fitMode = null;
      this.requestDraw();
    }

    zoomAt(multiplier, x, y) {
      if (!Number.isFinite(multiplier) || multiplier <= 0) return;
      const [worldX, worldY] = this.toWorld(x, y);
      const scale = clamp(this.camera.scale * multiplier, this.minimumScale(), MAX_SCALE);
      this.camera.scale = scale;
      this.camera.x = worldX - (x - this.width / 2) / scale;
      this.camera.y = worldY - (y - this.height / 2) / scale;
      this.keepCameraInBounds();
      this.fitMode = null;
      this.requestDraw();
    }

    zoomBy(multiplier) {
      this.zoomAt(multiplier, this.width / 2, this.height / 2);
    }

    bindInteraction() {
      const canvas = this.canvas;
      const location = event => {
        const { left, top } = canvas.getBoundingClientRect();
        return { x: event.clientX - left, y: event.clientY - top };
      };
      canvas.addEventListener("pointerdown", event => {
        if (event.button !== 0) return;
        const point = location(event);
        this.pointers.set(event.pointerId, { ...point, startX: point.x, startY: point.y });
        if (this.pointers.size === 1) this.dragged = false;
        else this.dragged = true;
        canvas.setPointerCapture(event.pointerId);
      });
      canvas.addEventListener("pointermove", event => {
        const previous = this.pointers.get(event.pointerId);
        if (!previous) return;
        const current = { ...previous, ...location(event) };
        this.pointers.set(event.pointerId, current);
        if (this.pointers.size > 1) {
          const peer = [...this.pointers.entries()].find(([id]) => id !== event.pointerId)[1];
          const oldGap = Math.hypot(previous.x - peer.x, previous.y - peer.y);
          const newGap = Math.hypot(current.x - peer.x, current.y - peer.y);
          this.move((current.x - previous.x) / 2, (current.y - previous.y) / 2);
          if (oldGap > 3 && newGap > 3) this.zoomAt(newGap / oldGap, (current.x + peer.x) / 2, (current.y + peer.y) / 2);
        } else if (this.dragged) {
          this.move(current.x - previous.x, current.y - previous.y);
        } else if (Math.hypot(current.x - current.startX, current.y - current.startY) > 5) {
          this.dragged = true;
          canvas.style.cursor = "grabbing";
          this.move(current.x - current.startX, current.y - current.startY);
        }
      });
      canvas.addEventListener("pointerup", event => {
        if (!this.pointers.has(event.pointerId)) return;
        if (this.pointers.size === 1 && !this.dragged) {
          const { x, y } = location(event);
          this.pick(x, y);
        }
        this.pointers.delete(event.pointerId);
        if (!this.pointers.size) canvas.style.cursor = "crosshair";
      });
      const cancel = event => {
        this.pointers.delete(event.pointerId);
        if (!this.pointers.size) canvas.style.cursor = "crosshair";
      };
      canvas.addEventListener("pointercancel", cancel);
      canvas.addEventListener("lostpointercapture", cancel);
      canvas.addEventListener("wheel", event => {
        event.preventDefault();
        const { x, y } = location(event);
        const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? this.height : 1);
        this.zoomAt(Math.exp(-clamp(delta, -240, 240) * 0.0028), x, y);
      }, { passive: false });
      canvas.addEventListener("keydown", event => {
        switch (event.key) {
          case "ArrowLeft": this.move(55, 0); break;
          case "ArrowRight": this.move(-55, 0); break;
          case "ArrowUp": this.move(0, 55); break;
          case "ArrowDown": this.move(0, -55); break;
          case "+":
          case "=": this.zoomBy(1.3); break;
          case "-": this.zoomBy(1 / 1.3); break;
          case "Enter": this.pick(this.width / 2, this.height / 2); break;
          default: return;
        }
        event.preventDefault();
      });
      canvas.addEventListener("focus", () => this.requestDraw());
      canvas.addEventListener("blur", () => this.requestDraw());
    }

    requestDraw() {
      if (this.frame) return;
      this.frame = requestAnimationFrame(() => {
        this.frame = null;
        this.draw();
      });
    }

    stroke(path, color, width, dash = []) {
      const ctx = this.context;
      const scale = this.camera.scale;
      ctx.strokeStyle = color;
      ctx.lineWidth = width / scale;
      ctx.setLineDash(dash.map(part => part / scale));
      ctx.stroke(path);
      ctx.setLineDash([]);
    }

    drawRoads(cells, bounds, muted) {
      const visible = cells.filter(cell => overlaps(cell.bounds, bounds));
      const ctx = this.context;
      const { scale } = this.camera;
      const paint = (level, color, width) => {
        ctx.strokeStyle = color;
        ctx.lineWidth = width / scale;
        for (const cell of visible) if (cell[level]) ctx.stroke(cell[level]);
      };
      if (scale < OVERVIEW_SCALE) {
        paint("minor", muted ? COLORS.mutedRoad : COLORS.minorOutline, 0.9);
        paint("major", muted ? "#d0d4c9" : COLORS.majorOutline, 2.2);
        if (!muted) paint("major", COLORS.roadFill, 1);
        return;
      }
      if (muted) {
        paint("major", "#d0d4c9", 3.2);
        paint("minor", COLORS.mutedRoad, 2.2);
        paint("trail", "#d9ddd2", 1);
        return;
      }
      paint("trail", COLORS.trail, 1.15);
      paint("minor", COLORS.minorOutline, 4.2);
      paint("minor", COLORS.roadFill, 2.5);
      paint("major", COLORS.majorOutline, 7);
      paint("major", COLORS.roadFill, 5.1);
    }

    drawLandmarks() {
      const ctx = this.context;
      const boxes = [];
      for (const place of this.landmarks) {
        if (this.camera.scale < 0.22 && !["station", "gate", "transport"].includes(place.category)) continue;
        const [x, y] = this.toScreen(place.point);
        if (x < 22 || x > this.width - 22 || y < 23 || y > this.height - 38) continue;
        if ([this.source, this.target].filter(Number.isInteger).some(node => {
          const [markerX, markerY] = this.toScreen(this.nodePoints[node]);
          return Math.hypot(x - markerX, y - markerY) < 24;
        })) continue;
        ctx.font = "600 11px " + FONT_FAMILY;
        const width = ctx.measureText(place.name).width;
        const bounds = [x - width / 2 - 4, y - 14, x + width / 2 + 4, y + 2];
        if (bounds[0] < 8 || bounds[2] > this.width - 8) continue;
        if (boxes.some(box => bounds[0] < box[2] && bounds[2] > box[0] &&
            bounds[1] < box[3] + 4 && bounds[3] > box[1] - 4)) continue;
        boxes.push(bounds);
        ctx.textAlign = "center";
        ctx.textBaseline = "alphabetic";
        ctx.lineJoin = "round";
        ctx.lineWidth = 3;
        ctx.strokeStyle = "#f7f8f1";
        ctx.strokeText(place.name, x, y - 4);
        ctx.fillStyle = COLORS.label;
        ctx.fillText(place.name, x, y - 4);
      }
    }

    drawMarker(index, text, color) {
      if (!Number.isInteger(index) || !this.nodePoints[index]) return;
      const ctx = this.context;
      const [x, y] = this.toScreen(this.nodePoints[index]);
      ctx.save();
      ctx.shadowColor = "#263d4933";
      ctx.shadowBlur = 8;
      ctx.shadowOffsetY = 3;
      ctx.beginPath();
      ctx.moveTo(x, y + 1);
      ctx.quadraticCurveTo(x - 3, y - 4, x - 10, y - 11);
      ctx.bezierCurveTo(x - 20, y - 22, x - 12, y - 38, x, y - 38);
      ctx.bezierCurveTo(x + 12, y - 38, x + 20, y - 22, x + 10, y - 11);
      ctx.quadraticCurveTo(x + 3, y - 4, x, y + 1);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.shadowColor = "transparent";
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();
      ctx.font = "800 14px " + FONT_FAMILY;
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, x, y - 23);
      ctx.restore();
    }

    drawScale() {
      const ctx = this.context;
      const range = [5000, 2000, 1000, 500, 200, 100, 50, 20, 10, 5];
      const distance = range.find(value => value * this.camera.scale <= 86) || 5;
      const x = 18;
      const y = this.height - 19;
      const length = distance * this.camera.scale;
      ctx.save();
      ctx.font = "600 10px " + FONT_FAMILY;
      ctx.textAlign = "left";
      ctx.textBaseline = "bottom";
      ctx.fillStyle = COLORS.label;
      ctx.strokeStyle = COLORS.label;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, y - 4);
      ctx.lineTo(x, y);
      ctx.lineTo(x + length, y);
      ctx.lineTo(x + length, y - 4);
      ctx.stroke();
      ctx.fillText(distance >= 1000 ? distance / 1000 + " km" : distance + " m", x, y - 7);
      ctx.restore();
    }

    draw() {
      if (!this.width || !this.context) return;
      const ctx = this.context;
      const { x, y, scale } = this.camera;
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      ctx.fillStyle = COLORS.ground;
      ctx.fillRect(0, 0, this.width, this.height);
      ctx.setTransform(this.dpr * scale, 0, 0, this.dpr * scale,
        this.dpr * (this.width / 2 - x * scale), this.dpr * (this.height / 2 - y * scale));
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.fillStyle = COLORS.campusFill;
      ctx.fill(this.boundary);
      this.stroke(this.boundary, COLORS.campusBorder, 1.5, [5, 5]);
      if (scale > 0.16) {
        ctx.fillStyle = COLORS.building;
        ctx.fill(this.buildings);
        this.stroke(this.buildings, COLORS.buildingBorder, 0.8);
      }
      const visibleRoadBounds = [...this.toWorld(-8, -8), ...this.toWorld(this.width + 8, this.height + 8)];
      this.drawRoads(this.roadPaths.outer, visibleRoadBounds, this.scope === "campus");
      this.drawRoads(this.roadPaths.campus, visibleRoadBounds, false);
      if (this.shortest && this.selected !== this.shortest) {
        this.stroke(this.shortest.path, "#ffffff", 7);
        this.stroke(this.shortest.path, COLORS.comparison, 4, [4.5, 5]);
      }
      if (this.selected) {
        this.stroke(this.selected.path, "#ffffff", 9.5);
        this.stroke(this.selected.path, COLORS.blue, 5.7);
        this.stroke(this.selected.stairs, COLORS.violet, 5.7);
        this.stroke(this.selected.stairs, "#ffffff", 1.3, [2, 4.5]);
      }
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      this.drawLandmarks();
      this.drawMarker(this.source, "A", COLORS.blue);
      this.drawMarker(this.target, "B", COLORS.red);
      this.drawScale();
      if (document.activeElement === this.canvas && this.canvas.matches(":focus-visible")) {
        ctx.strokeStyle = "#34465d";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(this.width / 2 - 7, this.height / 2);
        ctx.lineTo(this.width / 2 + 7, this.height / 2);
        ctx.moveTo(this.width / 2, this.height / 2 - 7);
        ctx.lineTo(this.width / 2, this.height / 2 + 7);
        ctx.stroke();
      }
    }
  }

  globalThis.CampusMap = CampusMap;
})();
