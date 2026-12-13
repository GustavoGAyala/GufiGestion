from flask import Flask
import datetime

app = Flask(__name__)

@app.route("/")
def inicio():
    ahora = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    return f"""
    <!DOCTYPE html>
    <html lang="es">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>GufiGestion</title>
        <style>
            body {{
                font-family: Arial, sans-serif;
                background-color: #f4f6f8;
                margin: 0;
                padding: 20px;
                text-align: center;
            }}
            .contenedor {{
                max-width: 600px;
                margin: 50px auto;
                background: white;
                padding: 40px;
                border-radius: 12px;
                box-shadow: 0 4px 12px rgba(0,0,0,0.1);
            }}
            h1 {{
                color: #1e3a8a;
            }}
            p {{
                color: #333;
                font-size: 16px;
            }}
            .fecha {{
                background: #e0e7ff;
                padding: 10px;
                border-radius: 6px;
                font-weight: bold;
                color: #1e3a8a;
            }}
        </style>
    </head>
    <body>
        <div class="contenedor">
            <h1>GufiGestion</h1>
            <p>Tu ERP para micro emprendimientos.</p>
            <p>El servidor está funcionando correctamente.</p>
            <p class="fecha">Fecha y hora del servidor: {ahora}</p>
        </div>
    </body>
    </html>
    """

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)