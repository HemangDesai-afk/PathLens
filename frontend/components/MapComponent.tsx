'use client';

import { useEffect, useRef, useState, useCallback } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import 'leaflet.markercluster';
import 'leaflet.markercluster/dist/MarkerCluster.css';
import 'leaflet.markercluster/dist/MarkerCluster.Default.css';

// Fix for default marker icons in Next.js
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
});

interface MapNode {
  osmid: string;
  x: number; // longitude
  y: number; // latitude
  score?: number;
  type?: string;
}

interface MarkovHex {
  h3: string;
  coordinates: [number, number][];
  demand_shift: number;
}

interface MapSuggestion {
  geometry: {
    coordinates: [number, number];
  } | null;
  properties: {
    // Frontend naming
    id?: string;
    amenity_type?: string;
    description?: string;
    // Backend naming (from optimization POIs)
    osmid?: string;
    amenity?: string;
    travel_time_min?: number;
    optimization_mode?: string;
    mode_name?: string;
  };
}

interface MapComponentProps {
  nodes?: MapNode[];
  suggestions?: MapSuggestion[];
  existingPois?: MapSuggestion[]; 
  selectedSuggestionIds?: Set<string>;
  onSuggestionClick?: (id: string) => void;
  center?: [number, number];
  zoom?: number;
  className?: string;
  onMapReady?: (map: L.Map) => void;
  onContainerReady?: (container: HTMLDivElement) => void;
  drawingMode?: boolean;
  onBoundsDrawn?: (bounds: L.LatLngBounds) => void;
  enableClustering?: boolean;
  maxMarkersBeforeClustering?: number;
  markovHexagons?: MarkovHex[];
}

export default function MapComponent({
  nodes = [],
  suggestions = [],
  existingPois = [],
  selectedSuggestionIds = new Set(),
  onSuggestionClick,
  center = [12.9716, 77.5946],
  zoom = 12,
  className,
  onMapReady,
  onContainerReady,
  drawingMode = false,
  onBoundsDrawn,
  enableClustering = true,
  maxMarkersBeforeClustering = 500,
  markovHexagons = [],
}: MapComponentProps) {
  const mapContainerRef = useRef<HTMLDivElement>(null);
  const rectangleRef = useRef<L.Rectangle | null>(null);
  const markersRef = useRef<Map<string, L.CircleMarker>>(new Map());
  const hexLayersRef = useRef<Map<string, L.Polygon>>(new Map());
  const markerClusterGroupRef = useRef<L.MarkerClusterGroup | null>(null);
  const chunkTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const [mapInstance, setMapInstance] = useState<L.Map | null>(null);

  useEffect(() => {
    if (!mapContainerRef.current || mapInstance) return;

    const map = L.map(mapContainerRef.current, {
      center,
      zoom,
      zoomControl: true,
    });

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map);

    setMapInstance(map);

    if (onMapReady) {
      onMapReady(map);
    }

    return () => {
      map.remove();
      setMapInstance(null);
    };
  }, []);

  useEffect(() => {
    if (!mapInstance) return;

    const map = mapInstance;
    const shouldCluster = enableClustering && nodes.length > maxMarkersBeforeClustering;

    const currentMarkers = markersRef.current;
    currentMarkers.forEach(marker => map.removeLayer(marker));
    currentMarkers.clear();

    if (markerClusterGroupRef.current) {
      markerClusterGroupRef.current.clearLayers();
      map.removeLayer(markerClusterGroupRef.current);
      markerClusterGroupRef.current = null;
    }

    if (shouldCluster) {
      markerClusterGroupRef.current = L.markerClusterGroup({
        maxClusterRadius: 50,
        spiderfyOnMaxZoom: true,
        showCoverageOnHover: false,
        zoomToBoundsOnClick: true,
        iconCreateFunction: (cluster) => {
          const count = cluster.getChildCount();
          let size = 'small';
          if (count > 100) size = 'large';
          else if (count > 10) size = 'medium';

          return L.divIcon({
            html: `<div><span>${count}</span></div>`,
            className: `marker-cluster marker-cluster-${size}`,
            iconSize: L.point(40, 40)
          });
        },
        chunkedLoading: true,
        chunkInterval: 200,
        chunkDelay: 50,
      });
      map.addLayer(markerClusterGroupRef.current);
    }

    const markers: L.CircleMarker[] = [];
    nodes.forEach((node) => {
      if (!node.y || !node.x) return;

      const color = getNodeColor(node.score);
      const marker = L.circleMarker([node.y, node.x], {
        radius: shouldCluster ? 4 : 5,
        fillColor: color,
        color: '#fff',
        weight: 1,
        opacity: 0.8,
        fillOpacity: 0.6,
      });

      marker.bindPopup(`Node ID: ${node.osmid}<br/>Score: ${node.score?.toFixed(1) || 'N/A'}`);
      markers.push(marker);
      currentMarkers.set(`node-${node.osmid}`, marker);
    });

    if (shouldCluster && markerClusterGroupRef.current) {
      markerClusterGroupRef.current.addLayers(markers);
    } else {
      markers.forEach(marker => marker.addTo(map));
    }

    if (chunkTimeoutRef.current) {
      clearTimeout(chunkTimeoutRef.current);
    }

    const CHUNK_SIZE = 500;
    const processPoiChunk = (startIndex: number) => {
      if (!mapInstance || mapInstance !== map) return;
      const endIndex = Math.min(startIndex + CHUNK_SIZE, existingPois.length);
      const chunk = existingPois.slice(startIndex, endIndex);

      chunk.forEach((poi) => {
        if (!poi.geometry?.coordinates) return;
        const [lng, lat] = poi.geometry.coordinates;
        const id = `exist-${poi.properties.id || poi.properties.osmid}`;
        
        const marker = L.circleMarker([lat, lng], {
          radius: 6,
          fillColor: '#3b82f6',
          color: '#fff',
          weight: 1.5,
          opacity: 0.9,
          fillOpacity: 0.7,
        });

        marker.bindTooltip(`Existing: ${poi.properties.amenity_type || poi.properties.amenity}`);
        marker.addTo(map);
        currentMarkers.set(id, marker);
      });

      if (endIndex < existingPois.length) {
        chunkTimeoutRef.current = setTimeout(() => processPoiChunk(endIndex), 50);
      }
    };

    if (existingPois.length > 0) {
      chunkTimeoutRef.current = setTimeout(() => processPoiChunk(0), 0);
    }

    suggestions.forEach((suggestion) => {
      if (!suggestion.geometry?.coordinates) return;
      const [lng, lat] = suggestion.geometry.coordinates;
      const poiId = suggestion.properties.id || suggestion.properties.osmid || 'unknown';
      const id = `sugg-${poiId}`;

      const marker = L.circleMarker([lat, lng], {
        radius: 8,
        fillColor: '#10b981',
        color: '#fff',
        weight: 2,
        opacity: 1,
        fillOpacity: 0.8,
      });

      marker.bindTooltip(`New: ${suggestion.properties.amenity_type || suggestion.properties.amenity}`);
      if (onSuggestionClick) marker.on('click', () => onSuggestionClick(poiId));
      marker.addTo(map);
      currentMarkers.set(id, marker);
    });

    return () => {
      if (chunkTimeoutRef.current) clearTimeout(chunkTimeoutRef.current);
    };
  }, [mapInstance, nodes, suggestions, existingPois, enableClustering, maxMarkersBeforeClustering, selectedSuggestionIds, onSuggestionClick]);

  useEffect(() => {
    if (!mapInstance) return;
    const map = mapInstance;
    
    hexLayersRef.current.forEach(layer => map.removeLayer(layer));
    hexLayersRef.current.clear();
    
    if (!markovHexagons || markovHexagons.length === 0) return;
    
    markovHexagons.forEach(hex => {
      if (!hex.coordinates?.length) return;
      const latlngs = hex.coordinates.map(coord => [coord[1], coord[0]] as L.LatLngTuple);
      const color = getHexColor(hex.demand_shift);
      
      const polygon = L.polygon(latlngs, {
        fillColor: color,
        fillOpacity: 0.4,
        color: color,
        weight: 1,
        opacity: 0.8,
        className: 'markov-hex'
      });
      
      polygon.bindPopup(`<b>Markov Zone</b><br/>Shift: ${(hex.demand_shift * 100).toFixed(1)}%`);
      polygon.addTo(map);
      hexLayersRef.current.set(hex.h3, polygon);
    });
  }, [mapInstance, markovHexagons]);

  const startLatLngRef = useRef<L.LatLng | null>(null);

  const handleMouseDown = (e: React.MouseEvent) => {
    if (!mapInstance) return;
    const rect = mapContainerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const point = L.point(e.clientX - rect.left, e.clientY - rect.top);
    const latlng = mapInstance.containerPointToLatLng(point);
    startLatLngRef.current = latlng;
    if (rectangleRef.current) {
      mapInstance.removeLayer(rectangleRef.current);
      rectangleRef.current = null;
    }
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (!startLatLngRef.current || !mapInstance) return;
    const rect = mapContainerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const point = L.point(e.clientX - rect.left, e.clientY - rect.top);
    const latlng = mapInstance.containerPointToLatLng(point);
    if (rectangleRef.current) mapInstance.removeLayer(rectangleRef.current);
    const bounds = L.latLngBounds(startLatLngRef.current, latlng);
    rectangleRef.current = L.rectangle(bounds, { color: '#23CE6B', weight: 2, fillOpacity: 0.2 }).addTo(mapInstance);
  };

  const handleMouseUp = (e: React.MouseEvent) => {
    if (!startLatLngRef.current || !mapInstance) return;
    const rect = mapContainerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const point = L.point(e.clientX - rect.left, e.clientY - rect.top);
    const latlng = mapInstance.containerPointToLatLng(point);
    if (rectangleRef.current) mapInstance.removeLayer(rectangleRef.current);
    const bounds = L.latLngBounds(startLatLngRef.current, latlng);
    if (onBoundsDrawn) onBoundsDrawn(bounds);
    startLatLngRef.current = null;
  };

  const wrapperRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (mapInstance && wrapperRef.current && onContainerReady) {
      onContainerReady(wrapperRef.current);
    }
  }, [mapInstance, onContainerReady]);

  return (
    <div ref={wrapperRef} className="relative w-full h-full">
      <div ref={mapContainerRef} className={className} />
      {drawingMode && (
        <div
          className="absolute inset-0 z-[1000] cursor-crosshair"
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
        />
      )}
    </div>
  );
}

function getNodeColor(score?: number): string {
  if (score === undefined) return '#8fd6ff';
  const colorScale = ['#ff0000', '#ff4d00', '#ff9900', '#ffcc00', '#ffff00', '#ccff00', '#99ff00', '#66ff00', '#33ff00', '#00ff00'];
  return colorScale[Math.min(9, Math.floor(score / 10))];
}

function getHexColor(shift: number): string {
  if (shift > 0.8) return '#ef4444';
  if (shift > 0.6) return '#f97316';
  if (shift > 0.4) return '#eab308';
  if (shift > 0.2) return '#84cc16';
  return '#22c55e';
}
