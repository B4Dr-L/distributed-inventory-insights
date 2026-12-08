package com.example.insights.repository;

import com.example.insights.model.OrderItem;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

import java.util.List;

public interface OrderItemRepository extends JpaRepository<OrderItem, Long> {

    @Query("SELECT oi.itemSku, SUM(oi.quantity), SUM(oi.quantity * oi.unitPrice) " +
           "FROM OrderItem oi " +
           "GROUP BY oi.itemSku " +
           "ORDER BY SUM(oi.quantity) DESC, SUM(oi.quantity * oi.unitPrice) DESC")
    List<Object[]> findTopSellingSkus(Pageable pageable);
}
