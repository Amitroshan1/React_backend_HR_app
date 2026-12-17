import HrModuleHeader from './HrModuleHeader';
import React, { useState, useCallback } from 'react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { MapPin } from 'lucide-react';
import './AddLocation.css';
import { getAccessToken } from "../../utils/authSession";

const HR_API_BASE = '/api/HumanResource';

const parseCoordinate = (raw) => {
  const text = String(raw || '').trim();
  if (!text) return 0;
  const decimal = Number(text);
  if (Number.isFinite(decimal) && !/[°º'′"″]/.test(text)) return decimal;
  const match = text.match(
    /^\s*([+-]?\d+(?:\.\d+)?)(?:\s*[°º]\s*(\d+(?:\.\d+)?)?)?(?:\s*['′]\s*(\d+(?:\.\d+)?)?)?(?:\s*["″]\s*)?\s*([NnSsEeWw])?\s*$/
  );
  if (!match) return null;
  const degrees = parseFloat(match[1]);
  const minutes = parseFloat(match[2] || '0');
  const seconds = parseFloat(match[3] || '0');
  let value = Math.abs(degrees) + minutes / 60 + seconds / 3600;
  if (degrees < 0) value = -value;
  const hemisphere = (match[4] || '').toUpperCase();
  if (hemisphere === 'S' || hemisphere === 'W') value = -Math.abs(value);
  return Number.isFinite(value) ? value : null;
};

export const AddLocation = ({ onBack }) => {
  const [form, setForm] = useState({ name: '', latitude: '', longitude: '', radius: '100', grace: '25' });
  const [locations, setLocations] = useState([]);
  const [loading, setLoading] = useState(false);
  const [submitLoading, setSubmitLoading] = useState(false);
  const [deleteLoading, setDeleteLoading] = useState(null);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const getAuthHeaders = useCallback(() => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, []);

  const showStatus = useCallback((next = {}) => {
    setError(next.error || '');
    setSuccess(next.success || '');
  }, []);

  const fetchLocations = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${HR_API_BASE}/locations`, { headers: getAuthHeaders() });
      const data = await res.json();
      if (res.ok && data.success) {
        setLocations(data.locations || []);
      } else {
        showStatus({ error: data.message || 'Failed to load locations' });
      }
    } catch {
      showStatus({ error: 'Network error. Please try again.' });
    } finally {
      setLoading(false);
    }
  }, [getAuthHeaders, showStatus]);

  useRefreshOnNavigate(() => {
    fetchLocations();
  });

  const handleChange = (e) => {
    const { name, value } = e.target;
    setForm((p) => ({ ...p, [name]: value }));
    showStatus({});
  };

  const handleAdd = async (e) => {
    e.preventDefault();
    const name = (form.name || '').trim();
    if (!name) {
      showStatus({ error: 'Location name is mandatory' });
      return;
    }
    if (name.length > 255) {
      showStatus({ error: 'Location name must be 255 characters or fewer' });
      return;
    }
    const latitude = parseCoordinate(form.latitude);
    const longitude = parseCoordinate(form.longitude);
    if (latitude == null || longitude == null) {
      showStatus({
        error: 'Enter latitude and longitude as decimals or degrees, for example 28.4089 or 28° 24\' 32" N',
      });
      return;
    }
    if (submitLoading) return;
    showStatus({});
    setSubmitLoading(true);
    try {
      const res = await fetch(`${HR_API_BASE}/locations`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({
          name: name,
          latitude,
          longitude,
          radius: form.radius ? parseFloat(form.radius) : 100,
          grace: form.grace !== '' && form.grace != null ? parseFloat(form.grace) : 25,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        showStatus({ error: data.message || 'Failed to add location' });
        return;
      }
      showStatus({ success: 'Location added successfully' });
      setForm({ name: '', latitude: '', longitude: '', radius: '100', grace: '25' });
      fetchLocations();
    } catch {
      showStatus({ error: 'Network error. Please try again.' });
    } finally {
      setSubmitLoading(false);
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm('Are you sure you want to delete this location?')) return;
    setDeleteLoading(id);
    showStatus({});
    try {
      const res = await fetch(`${HR_API_BASE}/locations/${id}`, {
        method: 'DELETE',
        headers: getAuthHeaders(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        showStatus({ error: data.message || 'Failed to delete' });
        return;
      }
      showStatus({ success: 'Location deleted successfully' });
      fetchLocations();
    } catch {
      showStatus({ error: 'Network error. Please try again.' });
    } finally {
      setDeleteLoading(null);
    }
  };

  return (
    <div className="location-page-wrapper hr-work">
      <div className="location-container">
        <HrModuleHeader group="admin" title="Office locations" onBack={onBack}
          description="Set the coordinates and attendance radius for each office." />
        <div className="location-card">
          <h2>New location</h2>

          <form className="search-section" onSubmit={handleAdd}>
            <div className="input-group">
              <label htmlFor="office-location">Location Name</label>
              <input id="office-location"
                type="text"
                name="name"
                placeholder="Enter location name"
                value={form.name}
                onChange={handleChange}
              />
            </div>
            <div className="input-row">
              <div className="input-group flex-1">
                <label htmlFor="office-latitude">Latitude</label>
                <input id="office-latitude"
                  type="text"
                  name="latitude"
                  placeholder="Latitude"
                  value={form.latitude}
                  onChange={handleChange}
                />
              </div>
              <div className="input-group flex-1">
                <label htmlFor="office-longitude">Longitude</label>
                <input id="office-longitude"
                  type="text"
                  name="longitude"
                  placeholder="Longitude"
                  value={form.longitude}
                  onChange={handleChange}
                />
              </div>
            </div>
            <div className="input-row">
              <div className="input-group flex-1">
                <label htmlFor="office-radius">Radius (meters)</label>
                <input id="office-radius"
                  type="text"
                  name="radius"
                  placeholder="100"
                  value={form.radius}
                  onChange={handleChange}
                />
              </div>
              <div className="input-group flex-1">
                <label htmlFor="office-grace">Grace (meters)</label>
                <input id="office-grace"
                  type="text"
                  name="grace"
                  placeholder="25"
                  value={form.grace}
                  onChange={handleChange}
                />
              </div>
            </div>
            <p className="location-card-subtitle" style={{ marginTop: 0, marginBottom: 12 }}>
              Grace adds a buffer around the office boundary. Attendance checks also use GPS accuracy.
            </p>
            {error ? <p className="location-error-msg" role="alert">{error}</p> : null}
            {!error && success ? <p className="location-success-msg" role="status">{success}</p> : null}
            <button type="submit" className="btn-add-blue" disabled={submitLoading}>
              <MapPin size={18} /> {submitLoading ? 'Adding...' : 'Add Location'}
            </button>
          </form>

          <div className="results-section">
            <h2>Existing locations</h2>
            {loading ? (
              <p className="location-loading">Loading...</p>
            ) : locations.length === 0 ? (
              <p className="location-empty">No locations added yet.</p>
            ) : (
              <div className="table-responsive">
                <table className="location-table">
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Latitude</th>
                      <th>Longitude</th>
                      <th>Radius (m)</th>
                      <th>Grace (m)</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {locations.map((loc) => (
                      <tr key={loc.id}>
                        <td>{loc.name}</td>
                        <td>{loc.latitude}</td>
                        <td>{loc.longitude}</td>
                        <td>{loc.radius}</td>
                        <td>{loc.grace ?? 25}</td>
                        <td>
                          <button
                            className="btn-delete-red"
                            onClick={() => handleDelete(loc.id)}
                            disabled={deleteLoading === loc.id}
                          >
                            {deleteLoading === loc.id ? 'Deleting...' : 'Delete'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
