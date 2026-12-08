package com.example.inventory.repository;

import com.example.inventory.model.InventoryItem;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

import java.util.List;
import java.util.Optional;

public interface InventoryItemRepository extends JpaRepository<InventoryItem, Long> {

    Optional<InventoryItem> findBySkuIgnoreCase(String sku);

    boolean existsBySkuIgnoreCase(String sku);

    List<InventoryItem> findByCategoryIgnoreCaseOrderBySkuAsc(String category);

    List<InventoryItem> findAllByOrderBySkuAsc();

    @Query("SELECT i FROM InventoryItem i WHERE i.stockQuantity <= i.reorderThreshold ORDER BY i.stockQuantity ASC, i.sku ASC")
    List<InventoryItem> findLowStockItems();

    @Query("SELECT i FROM InventoryItem i WHERE i.stockQuantity <= i.reorderThreshold AND LOWER(i.category) = LOWER(:category) ORDER BY i.stockQuantity ASC, i.sku ASC")
    List<InventoryItem> findLowStockItemsByCategory(String category);
}
