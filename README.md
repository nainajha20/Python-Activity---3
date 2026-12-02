# VISTORA

VISTORA is a Django e-commerce project with a product catalogue, shopping cart, checkout, demo payment options, analytics, sales reports, reviews, and order management.

## Features

- Product catalogue with categories and product images
- Shopping cart and quantity updates
- Checkout with delivery details
- Cash on Delivery, UPI demo, and card demo payment options
- UPI QR code that appears when **UPI (demo)** is selected
- QR code includes the final order amount
- Customer reviews
- Product price comparison
- Staff-only insights, reports, and order queue
- CSV and JSON transaction exports

## Requirements

- Windows 10 or Windows 11
- Python 3.10 or newer
- VS Code recommended
- Internet connection for the first package installation

## Project Folder Structure

After extracting the ZIP, the folders should look similar to this:

```text
VISTORA_Django_UPI_QR/
├── .venv/                  # Virtual environment created during setup
└── VISTORA_Django/
    ├── manage.py
    ├── requirements.txt
    ├── README.md
    ├── config/
    ├── store/
    ├── static/
    └── templates/
```

Important: run Django commands from the inner `VISTORA_Django` folder—the folder containing `manage.py`.

## First-Time Setup

Open the outer `VISTORA_Django_UPI_QR` folder in VS Code.

Open a new terminal with **Terminal → New Terminal**.

Create the virtual environment:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

When activation works, the terminal begins with `(.venv)`.

Install all required packages:

```powershell
cd .\VISTORA_Django\
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Create the database tables:

```powershell
python manage.py migrate
```

Add sample categories, products, reviews, price comparisons, and demo orders:

```powershell
python manage.py seed_demo
```

Start the website:

```powershell
python manage.py runserver
```

Open this address in a browser:

```text
http://127.0.0.1:8000/
```

## Every-Time Run Steps

Whenever you want to start the project again:

1. Open the outer `VISTORA_Django_UPI_QR` folder in VS Code.
2. Open a new terminal.
3. Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

4. Enter the Django project folder:

```powershell
cd .\VISTORA_Django\
```

5. Start the server:

```powershell
python manage.py runserver
```

6. Open:

```text
http://127.0.0.1:8000/
```

To stop the server, return to the terminal and press:

```text
Ctrl + C
```

## UPI QR Code Configuration

The checkout page displays a QR code when the customer chooses **UPI (demo)**.

Before using it outside a classroom demonstration, set your UPI ID in:

```text
VISTORA_Django/config/settings.py
```

Find:

```python
DEMO_UPI_ID = "your-upi-id@provider"
```

Replace it with the intended UPI ID:

```python
DEMO_UPI_ID = "yourname@yourbank"
```

Restart the Django server after changing this setting.

## Important UPI Demo Note

The QR code includes the final checkout amount and opens a UPI payment request when scanned.

However:

- This project does not verify whether payment was completed.
- Scanning the QR code does not automatically mark an order as paid.
- The QR feature is intended for a demo or college project.
- Real payment verification needs a payment gateway such as Razorpay, Cashfree, PayU, or another verified provider.

## Useful Commands

Run automated tests:

```powershell
python manage.py test store
```

Check for Django configuration problems:

```powershell
python manage.py check
```

Create a staff/admin account:

```powershell
python manage.py createsuperuser
```

Or create the included local demo administrator:

```powershell
python manage.py seed_demo --create-admin
```

Demo administrator credentials:

```text
Username: admin
Password: admin12345
```

Change or remove this account before sharing the project publicly.

## Main Pages

| Page | Address |
|---|---|
| Home | `http://127.0.0.1:8000/` |
| Products | `http://127.0.0.1:8000/products/` |
| Cart | `http://127.0.0.1:8000/cart/` |
| Checkout | `http://127.0.0.1:8000/checkout/` |
| Price comparison | `http://127.0.0.1:8000/price-compare/` |
| Admin | `http://127.0.0.1:8000/admin/` |
| Insights (staff) | `http://127.0.0.1:8000/insights/` |
| Sales reports (staff) | `http://127.0.0.1:8000/reports/sales/` |
| Order queue (staff) | `http://127.0.0.1:8000/manage/orders/` |

## Troubleshooting

### `requirements.txt` not found

You are probably in the outer folder. Enter the inner project folder:

```powershell
cd .\VISTORA_Django\
```

Then run:

```powershell
python -m pip install -r requirements.txt
```

### Virtual environment does not activate

Ensure you are in the outer `VISTORA_Django_UPI_QR` folder, then run:

```powershell
.\.venv\Scripts\Activate.ps1
```

### PowerShell blocks activation

Run this once:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Then activate again:

```powershell
.\.venv\Scripts\Activate.ps1
```

### Server says the port is already in use

Use a different port:

```powershell
python manage.py runserver 8001
```

Then open:

```text
http://127.0.0.1:8001/
```
