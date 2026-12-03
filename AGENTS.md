# Working in this HRMS repository

- Use the [module map](docs/MODULE_MAP.md) to find the relevant screen, API handler, service, and tests for the request. Start with that workflow and follow its direct dependencies as needed.
- For a UI change, start with the page and its stylesheet. For a behavior change, trace the user action through the API request, backend authorization and state changes, then check what the user sees after a reload.
- In large files such as `frontend/src/pages/HR/Hr.jsx`, `backend_HRMS/website/Human_resource.py`, and `backend_HRMS/website/auth.py`, search for the view key, endpoint, or function and read the relevant section.
- Check the related modules listed in the map when a change affects another role, a shared API response, a model, tenant isolation, or a background job. Start verification with the tests that cover the changed behavior.
- Update the map when a change moves a feature entry point or changes which modules depend on it.
