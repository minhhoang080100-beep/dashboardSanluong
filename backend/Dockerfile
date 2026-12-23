FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1

# Microsoft ODBC 17 is retained for compatibility with the local configuration.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg libgssapi-krb5-2 \
    && curl -fsSL https://packages.microsoft.com/config/debian/12/packages-microsoft-prod.deb -o /tmp/microsoft-prod.deb \
    && dpkg -i /tmp/microsoft-prod.deb \
    && rm /tmp/microsoft-prod.deb \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql17 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip==26.2.1 \
    && pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 dashboard

# Keep diagnostics, snapshots, and business data out of the runtime image.
COPY config.py database.py berth_scope.py report_comparison.py report_quality.py repository.py reporting.py snapshot_store.py state_backup.py backup_health.py control_store.py control_api.py manage_users.py workbook_io.py integration.py runtime_entrypoint.py main.py ./
COPY plan_alert_api.py plan_alerts.py plan_alert_eval.py plan_alert_monitor.py ./
COPY business_api.py business_data.py business_adjustments.py business_refresh.py business_files.py business_export.py business_goods.py business_specs.py ./
COPY business_monitor.py business_year.py ./
COPY corporate_api ./corporate_api
COPY bravo ./bravo
ENV DB_DRIVER="ODBC Driver 17 for SQL Server"
RUN mkdir -p /app/.data && chown -R dashboard:dashboard /app/.data
ENV DASHBOARD_STATE_PATH=/app/.data/control.sqlite3
USER dashboard
EXPOSE 8000
ENTRYPOINT ["python", "runtime_entrypoint.py"]
CMD ["python", "-m", "corporate_api.service"]
