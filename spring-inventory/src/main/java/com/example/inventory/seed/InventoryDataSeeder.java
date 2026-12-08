package com.example.inventory.seed;

import com.example.inventory.model.InventoryItem;
import com.example.inventory.model.StockMovement;
import com.example.inventory.repository.InventoryItemRepository;
import com.example.inventory.repository.StockMovementRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;

@Component
public class InventoryDataSeeder implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(InventoryDataSeeder.class);

    private final InventoryItemRepository itemRepository;
    private final StockMovementRepository movementRepository;

    public InventoryDataSeeder(InventoryItemRepository itemRepository, StockMovementRepository movementRepository) {
        this.itemRepository = itemRepository;
        this.movementRepository = movementRepository;
    }

    @Override
    @Transactional
    public void run(String... args) {
        if (itemRepository.count() > 0) {
            log.info("Inventory DB already seeded ({} items). Skipping.", itemRepository.count());
            return;
        }

        List<InventoryItem> items = List.of(
                // Low-stock items (including top sellers for rich cross-service demos)
                new InventoryItem("NV-MON-4K27", "NovaView 27\" 4K USB-C Monitor", "Monitors", 449.99, 4, 10),
                new InventoryItem("NV-HUB-USBC9", "NovaDock 9-in-1 Thunderbolt Hub", "Accessories", 89.99, 3, 15),
                new InventoryItem("NV-SSD-2TB", "NovaFlash 2TB NVMe Gen4 SSD", "Storage", 159.99, 5, 12),
                new InventoryItem("NV-KBD-MECH", "NovaType Tactile Mechanical Keyboard", "Peripherals", 129.99, 6, 8),

                // Healthy-stock catalog
                new InventoryItem("NV-LAP-PRO15", "NovaBook Pro 15\" Workstation", "Laptops", 1499.00, 18, 5),
                new InventoryItem("NV-LAP-AIR13", "NovaBook Air 13\" Ultrabook", "Laptops", 1099.00, 22, 6),
                new InventoryItem("NV-MON-UW34", "NovaView 34\" Ultrawide Curved Monitor", "Monitors", 699.99, 14, 5),
                new InventoryItem("NV-MOU-PRO", "NovaGlide Wireless Ergo Mouse", "Peripherals", 79.99, 45, 15),
                new InventoryItem("NV-CAM-4K", "NovaCam 4K AI Desk Webcam", "Peripherals", 119.99, 28, 10),
                new InventoryItem("NV-SSD-1TB", "NovaFlash 1TB NVMe Gen4 SSD", "Storage", 84.99, 36, 12),
                new InventoryItem("NV-CHG-140W", "NovaCharge 140W GaN USB-C Charger", "Accessories", 69.99, 52, 20),
                new InventoryItem("NV-STD-ALU", "NovaStand Aluminum Laptop Riser", "Accessories", 49.99, 31, 10)
        );
        itemRepository.saveAll(items);

        Instant now = Instant.now();
        List<StockMovement> movements = List.of(
                new StockMovement("NV-MON-4K27", 25, "RESTOCK", now.minus(20, ChronoUnit.DAYS)),
                new StockMovement("NV-MON-4K27", -12, "SALE", now.minus(10, ChronoUnit.DAYS)),
                new StockMovement("NV-MON-4K27", -9, "SALE", now.minus(2, ChronoUnit.DAYS)),

                new StockMovement("NV-HUB-USBC9", 40, "RESTOCK", now.minus(18, ChronoUnit.DAYS)),
                new StockMovement("NV-HUB-USBC9", -22, "SALE", now.minus(8, ChronoUnit.DAYS)),
                new StockMovement("NV-HUB-USBC9", -15, "SALE", now.minus(1, ChronoUnit.DAYS)),

                new StockMovement("NV-SSD-2TB", 30, "RESTOCK", now.minus(15, ChronoUnit.DAYS)),
                new StockMovement("NV-SSD-2TB", -18, "SALE", now.minus(6, ChronoUnit.DAYS)),
                new StockMovement("NV-SSD-2TB", -7, "SALE", now.minus(2, ChronoUnit.DAYS)),

                new StockMovement("NV-KBD-MECH", 20, "RESTOCK", now.minus(14, ChronoUnit.DAYS)),
                new StockMovement("NV-KBD-MECH", -12, "SALE", now.minus(5, ChronoUnit.DAYS)),
                new StockMovement("NV-KBD-MECH", -2, "ADJUSTMENT", now.minus(1, ChronoUnit.DAYS)),

                new StockMovement("NV-LAP-PRO15", 25, "RESTOCK", now.minus(21, ChronoUnit.DAYS)),
                new StockMovement("NV-LAP-PRO15", -7, "SALE", now.minus(4, ChronoUnit.DAYS)),

                new StockMovement("NV-MOU-PRO", 60, "RESTOCK", now.minus(16, ChronoUnit.DAYS)),
                new StockMovement("NV-MOU-PRO", -15, "SALE", now.minus(3, ChronoUnit.DAYS))
        );
        movementRepository.saveAll(movements);

        log.info("Seeded NovaTech Inventory DB with {} items and {} stock movements.", items.size(), movements.size());
    }
}
