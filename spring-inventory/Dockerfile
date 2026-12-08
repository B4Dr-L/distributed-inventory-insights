FROM maven:3.9.9-eclipse-temurin-17 AS build
WORKDIR /app

COPY spring-inventory/pom.xml .
RUN mvn dependency:go-offline -B

COPY proto/inventory.proto src/main/proto/inventory.proto
COPY spring-inventory/src src
RUN mvn clean package -DskipTests -Dproto.dir=src/main/proto -B

FROM eclipse-temurin:17-jre
WORKDIR /app
COPY --from=build /app/target/*.jar app.jar
EXPOSE 9090
ENTRYPOINT ["java", "-jar", "app.jar"]
