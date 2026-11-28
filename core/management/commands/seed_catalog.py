from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils.text import slugify
from core.models import Category, Product

class Command(BaseCommand):
    help = 'Seeds initial vegetable categories and products for live development and testing'

    def handle(self, *args, **options):
        self.stdout.write('Seeding FreshVeg Catalog...')

        categories_data = [
            {
                'name': 'Leafy Vegetables',
                'description': 'Fresh Spinach, Coriander, Mint, Fenugreek & Lettuce',
            },
            {
                'name': 'Root Vegetables',
                'description': 'Farm Carrots, Potatoes, Radish, Beetroot & Sweet Potato',
            },
            {
                'name': 'Seasonal Vegetables',
                'description': 'Green Peas, Cauliflower, Cabbage, Capsicum & Bottle Gourd',
            },
            {
                'name': 'Daily Essentials',
                'description': 'Tomatoes, Onions, Potatoes, Chillies & Lemons',
            },
        ]

        created_categories = {}
        for cat_info in categories_data:
            cat, created = Category.objects.get_or_create(
                slug=slugify(cat_info['name']),
                defaults={
                    'name': cat_info['name'],
                    'description': cat_info['description'],
                    'is_active': True,
                }
            )
            created_categories[cat.name] = cat
            status_str = 'Created' if created else 'Existing'
            self.stdout.write(f'  {status_str} category: {cat.name} (ID: {cat.id})')

        products_data = [
            {
                'name': 'Hydroponic Spinach',
                'category': created_categories['Leafy Vegetables'],
                'sku': 'VEG-SPN-001',
                'price': Decimal('40.00'),
                'discount_price': Decimal('30.00'),
                'unit': '250g bunch',
                'stock_quantity': 50,
                'is_featured': True,
                'description': 'Tender palak leaves, pesticide-free, hydroponically grown and cleaned.',
            },
            {
                'name': 'Fresh Coriander',
                'category': created_categories['Leafy Vegetables'],
                'sku': 'VEG-COR-001',
                'price': Decimal('20.00'),
                'discount_price': Decimal('15.00'),
                'unit': '100g bunch',
                'stock_quantity': 60,
                'is_featured': False,
                'description': 'Aromatic fresh coriander leaves directly from local organic farms.',
            },
            {
                'name': 'Organic Carrots',
                'category': created_categories['Root Vegetables'],
                'sku': 'VEG-CRT-001',
                'price': Decimal('55.00'),
                'discount_price': Decimal('45.00'),
                'unit': '500g',
                'stock_quantity': 80,
                'is_featured': True,
                'description': 'Sweet, crunchy orange carrots rich in Vitamin A and antioxidants.',
            },
            {
                'name': 'Farm Fresh Potatoes',
                'category': created_categories['Daily Essentials'],
                'sku': 'VEG-POT-001',
                'price': Decimal('35.00'),
                'discount_price': None,
                'unit': '1 kg',
                'stock_quantity': 150,
                'is_featured': False,
                'description': 'Grade-A earthy potatoes suitable for all traditional daily cooking.',
            },
            {
                'name': 'Red Ripe Tomatoes',
                'category': created_categories['Daily Essentials'],
                'sku': 'VEG-TOM-001',
                'price': Decimal('40.00'),
                'discount_price': Decimal('32.00'),
                'unit': '1 kg',
                'stock_quantity': 120,
                'is_featured': True,
                'description': 'Plump, farm-ripened juicy desi tomatoes bursting with flavor.',
            },
            {
                'name': 'Green Cauliflower',
                'category': created_categories['Seasonal Vegetables'],
                'sku': 'VEG-CAU-001',
                'price': Decimal('50.00'),
                'discount_price': Decimal('42.00'),
                'unit': '1 pc (600g)',
                'stock_quantity': 35,
                'is_featured': True,
                'description': 'Crisp, pest-free seasonal cauliflower with tightly packed florets.',
            },
            {
                'name': 'Sweet Green Peas',
                'category': created_categories['Seasonal Vegetables'],
                'sku': 'VEG-PEA-001',
                'price': Decimal('70.00'),
                'discount_price': Decimal('55.00'),
                'unit': '500g',
                'stock_quantity': 45,
                'is_featured': False,
                'description': 'Tender sweet seasonal green peas hand-shelled from cold farms.',
            },
        ]

        for prod_info in products_data:
            prod, created = Product.objects.get_or_create(
                slug=slugify(prod_info['name']),
                defaults=prod_info
            )
            status_str = 'Created' if created else 'Existing'
            self.stdout.write(f'  {status_str} product: {prod.name} (₹{prod.effective_price}, Stock: {prod.stock_quantity})')

        from datetime import time
        from core.models import DeliverySlot
        slots_data = [
            {'name': '⚡ Instant Express (20 - 30 mins)', 'start_time': time(7, 0), 'end_time': time(22, 0), 'max_orders': 100, 'delivery_date': None, 'is_active': True},
            {'name': '☀️ Morning Slot (7:00 AM - 10:00 AM)', 'start_time': time(7, 0), 'end_time': time(10, 0), 'max_orders': 50, 'delivery_date': None, 'is_active': True},
            {'name': '🌤️ Afternoon Slot (1:00 PM - 3:00 PM)', 'start_time': time(13, 0), 'end_time': time(15, 0), 'max_orders': 50, 'delivery_date': None, 'is_active': True},
            {'name': '🌅 Evening Slot (6:00 PM - 8:00 PM)', 'start_time': time(18, 0), 'end_time': time(20, 0), 'max_orders': 50, 'delivery_date': None, 'is_active': True},
        ]
        for slot_info in slots_data:
            slot, created = DeliverySlot.objects.get_or_create(name=slot_info['name'], defaults=slot_info)
            status_str = 'Created' if created else 'Existing'
            self.stdout.write(f'  {status_str} slot: {slot.name} (ID: {slot.id})')

        self.stdout.write(self.style.SUCCESS('Catalog and Delivery Slots seeded successfully!'))
