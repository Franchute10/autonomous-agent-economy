"use strict";

const API_BASE = window.AEOS_API_BASE || "https://3d8019ef-aeos-starter-api.frank-2e.workers.dev";
const ACCESS_TOKEN_KEY = "aeos_access_token";
const statusElement = document.getElementById("status");
const workspaceStatusElement = document.getElementById("workspace-status");
const authPanel = document.getElementById("auth-panel");
const workspacePanel = document.getElementById("workspace-panel");
const profilePanel = document.getElementById("profile-panel");
const loginForm = document.getElementById("login-form");
const signupForm = document.getElementById("signup-form");
const organizationForm = document.getElementById("organization-form");
const profileForm = document.getElementById("profile-form");
const organizationList = document.getElementById("organization-list");
const profileTitle = document.getElementById("profile-title");
const profileStatus = document.getElementById("profile-status");
let authConfig = null;
let selectedOrganization = null;

function setStatus(message, kind) {
  const target = workspacePanel && !workspacePanel.hidden ? workspaceStatusElement : statusElement;
  target.textContent = message;
  target.dataset.kind = kind || "info";
}

function setBusy(form, busy) {
  for (const control of form.querySelectorAll("button,input,textarea")) {
    control.disabled = busy;
  }
}

function showAuth(message) {
  workspacePanel.hidden = true;
  profilePanel.hidden = true;
  authPanel.hidden = false;
  if (message) setStatus(message);
}

function showWorkspace() {
  authPanel.hidden = true;
  workspacePanel.hidden = false;
}

async function readJson(response) {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

async function loadConfig() {
  let response;
  try {
    response = await fetch(API_BASE + "/api/v1/public-config", {
      method: "GET",
      credentials: "omit",
      cache: "no-store",
      headers: { Accept: "application/json" }
    });
    const data = await readJson(response);
    if (!response.ok) {
      throw new Error("configuration_http_" + response.status);
    }
    if (!data || !data.supabase_url || !data.supabase_publishable_key) {
      throw new Error("configuration_invalid_response");
    }
    authConfig = data;
  } catch (error) {
    if (error instanceof Error && error.message.startsWith("configuration_")) {
      throw error;
    }
    throw new Error("configuration_request_failed");
  }
}
async function authRequest(path, payload) {
  const response = await fetch(authConfig.supabase_url + path, {
    method: "POST",
    credentials: "omit",
    cache: "no-store",
    headers: {
      apikey: authConfig.supabase_publishable_key,
      "Content-Type": "application/json"
    },
    body: JSON.stringify(payload)
  });
  return { response, data: await readJson(response) };
}

function setAuthMode(mode) {
  const loginSelected = mode === "login";
  loginForm.hidden = !loginSelected;
  signupForm.hidden = loginSelected;
  for (const button of document.querySelectorAll("[data-auth-mode]")) {
    button.setAttribute("aria-pressed", String(button.dataset.authMode === mode));
  }
  setStatus("");
}

async function handleAuth(form, mode) {
  const values = new FormData(form);
  const email = String(values.get("email") || "").trim();
  const password = String(values.get("password") || "");
  if (mode === "signup" && password.length < 12) {
    setStatus("La contraseña debe tener al menos 12 caracteres.", "error");
    return;
  }
  setBusy(form, true);
  setStatus(mode === "signup" ? "Creando tu cuenta…" : "Validando tu acceso…");
  try {
    const redirect = "?redirect_to=" + encodeURIComponent(window.location.origin);
    const path = mode === "signup"
      ? "/auth/v1/signup" + redirect
      : "/auth/v1/token?grant_type=password";
    const result = await authRequest(path, { email, password });
    if (!result.response.ok) {
      setStatus("No pudimos completar el acceso. Revisa los datos e inténtalo de nuevo.", "error");
      return;
    }
    const token = result.data && result.data.access_token;
    if (!token) {
      setAuthMode("login");
      setStatus("Cuenta creada. Confirma tu correo y luego ingresa.");
      return;
    }
    sessionStorage.setItem(ACCESS_TOKEN_KEY, token);
    await loadOrganizations();
  } catch {
    setStatus("El servicio de acceso no está disponible. Inténtalo de nuevo.", "error");
  } finally {
    setBusy(form, false);
  }
}

async function apiRequest(path, options) {
  const token = sessionStorage.getItem(ACCESS_TOKEN_KEY);
  const headers = Object.assign({ Accept: "application/json" }, options.headers || {});
  if (token) headers.Authorization = "Bearer " + token;
  return fetch(API_BASE + path, Object.assign({}, options, {
    credentials: "omit",
    cache: "no-store",
    headers
  }));
}

function renderOrganizations(items) {
  organizationList.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "Aún no tienes organizaciones. Crea una para iniciar tu espacio de trabajo.";
    organizationList.appendChild(empty);
    return;
  }
  for (const item of items) {
    const card = document.createElement("article");
    card.className = "organization-item";
    const name = document.createElement("strong");
    name.textContent = item.name;
    const role = document.createElement("p");
    role.textContent = "Rol: " + item.role;
    const select = document.createElement("button");
    select.className = "organization-select";
    select.type = "button";
    select.textContent = "Abrir perfil";
    select.addEventListener("click", () => void openProfile(item));
    card.append(name, role, select);
    organizationList.appendChild(card);
  }
}

function showProfileStatus(message, kind) {
  profileStatus.textContent = message;
  profileStatus.dataset.kind = kind || "info";
}

function fillProfile(profile) {
  const values = profile || {};
  for (const field of profileForm.elements) {
    if (field.name) field.value = values[field.name] || "";
  }
  if (!values.business_name && selectedOrganization) {
    profileForm.elements.business_name.value = selectedOrganization.name;
  }
}

async function openProfile(organization) {
  selectedOrganization = organization;
  profileTitle.textContent = organization.name;
  profilePanel.hidden = false;
  organizationList.setAttribute("aria-busy", "true");
  for (const field of profileForm.elements) field.disabled = true;
  showProfileStatus("Cargando perfil…");
  try {
    const response = await apiRequest(
      "/api/v1/organizations/" + encodeURIComponent(organization.id) + "/profile",
      { method: "GET" }
    );
    const data = await readJson(response);
    if (response.status === 401) {
      sessionStorage.removeItem(ACCESS_TOKEN_KEY);
      showAuth("La sesión venció. Ingresa nuevamente.");
      return;
    }
    if (!response.ok || !data || !("profile" in data)) {
      showProfileStatus("No se pudo cargar el perfil. Vuelve a intentarlo.", "error");
      return;
    }
    fillProfile(data.profile);
    const canEdit = ["owner", "admin"].includes(organization.role);
    for (const field of profileForm.elements) field.disabled = !canEdit;
    showProfileStatus(canEdit ? "Perfil cargado." : "Solo lectura: necesitas rol de propietario o administrador para editar.");
  } catch {
    showProfileStatus("No se pudo conectar con AEOS. Inténtalo de nuevo.", "error");
  } finally {
    organizationList.removeAttribute("aria-busy");
  }
}

async function loadOrganizations() {
  const response = await apiRequest("/api/v1/organizations", { method: "GET" });
  const data = await readJson(response);
  if (response.status === 401) {
    sessionStorage.removeItem(ACCESS_TOKEN_KEY);
    showAuth("La sesión venció. Ingresa nuevamente.");
    return;
  }
  if (!response.ok || !data || !Array.isArray(data.organizations)) {
    setStatus("No se pudo cargar la lista. Vuelve a intentarlo.", "error");
    return;
  }
  showWorkspace();
  renderOrganizations(data.organizations);
  setStatus("Sesión iniciada.");
}

for (const button of document.querySelectorAll("[data-auth-mode]")) {
  button.addEventListener("click", () => setAuthMode(button.dataset.authMode));
}
loginForm.addEventListener("submit", event => {
  event.preventDefault();
  void handleAuth(loginForm, "login");
});
signupForm.addEventListener("submit", event => {
  event.preventDefault();
  void handleAuth(signupForm, "signup");
});
organizationForm.addEventListener("submit", async event => {
  event.preventDefault();
  const name = String(new FormData(organizationForm).get("name") || "").trim();
  if (name.length < 2 || name.length > 120) {
    setStatus("Escribe un nombre de 2 a 120 caracteres.", "error");
    return;
  }
  setBusy(organizationForm, true);
  setStatus("Creando la organización…");
  try {
    const response = await apiRequest("/api/v1/organizations", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": crypto.randomUUID()
      },
      body: JSON.stringify({ name })
    });
    if (response.status === 401) {
      sessionStorage.removeItem(ACCESS_TOKEN_KEY);
      showAuth("La sesión venció. Ingresa nuevamente.");
      return;
    }
    if (!response.ok) {
      setStatus("No se pudo crear la organización. Revisa el nombre e inténtalo de nuevo.", "error");
      return;
    }
    organizationForm.reset();
    await loadOrganizations();
  } catch {
    setStatus("No se pudo conectar con AEOS. Inténtalo de nuevo.", "error");
  } finally {
    setBusy(organizationForm, false);
  }
});
document.getElementById("logout-button").addEventListener("click", () => {
  sessionStorage.removeItem(ACCESS_TOKEN_KEY);
  organizationList.replaceChildren();
  selectedOrganization = null;
  showAuth("Sesión cerrada en esta pestaña.");
});
document.getElementById("profile-back").addEventListener("click", () => {
  profilePanel.hidden = true;
  selectedOrganization = null;
});
profileForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!selectedOrganization) return;
  const payload = Object.fromEntries(new FormData(profileForm).entries());
  for (const key of ["business_name", "industry", "website", "description", "products_services", "target_customer"]) {
    if (payload[key] === "") payload[key] = null;
  }
  const saveButton = profileForm.querySelector('button[type="submit"]');
  setBusy(profileForm, true);
  showProfileStatus("Guardando perfil…");
  try {
    const response = await apiRequest(
      "/api/v1/organizations/" + encodeURIComponent(selectedOrganization.id) + "/profile",
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }
    );
    const data = await readJson(response);
    if (response.status === 401) {
      sessionStorage.removeItem(ACCESS_TOKEN_KEY);
      showAuth("La sesión venció. Ingresa nuevamente.");
      return;
    }
    if (!response.ok || !data || !data.profile) {
      showProfileStatus(response.status === 403 ? "No tienes permiso para editar este perfil." : "No se pudo guardar el perfil. Revisa los campos e inténtalo de nuevo.", "error");
      return;
    }
    fillProfile(data.profile);
    showProfileStatus("Perfil guardado.");
  } catch {
    showProfileStatus("No se pudo conectar con AEOS. Inténtalo de nuevo.", "error");
  } finally {
    setBusy(profileForm, false);
    if (selectedOrganization && !["owner", "admin"].includes(selectedOrganization.role)) {
      for (const field of profileForm.elements) field.disabled = true;
    }
    if (saveButton) saveButton.disabled = Boolean(selectedOrganization && !["owner", "admin"].includes(selectedOrganization.role));
  }
});

async function start() {
  try {
    await loadConfig();
    const token = sessionStorage.getItem(ACCESS_TOKEN_KEY);
    if (token) {
      await loadOrganizations();
    } else {
      showAuth("");
    }
  } catch (error) {
    const reason =
      error instanceof Error && error.message.startsWith("configuration_")
        ? " (" + error.message + ")"
        : "";
    showAuth("El acceso está temporalmente fuera de servicio" + reason + ".");
  }
}
void start();
