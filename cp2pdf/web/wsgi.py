"""WSGI entrypoint for gunicorn / uWSGI / cloud hosts: `cp2pdf.web.wsgi:app`."""

from cp2pdf.web.app import create_app

app = create_app()
application = app
