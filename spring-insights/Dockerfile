FROM maven:3.9.9-eclipse-temurin-17 AS build
WORKDIR /app

COPY spring-insights/pom.xml .
RUN mvn dependency:go-offline -B

COPY proto/insights.proto src/main/proto/insights.proto
COPY spring-insights/src src
RUN mvn clean package -DskipTests -Dproto.dir=src/main/proto -B

FROM eclipse-temurin:17-jre
WORKDIR /app
COPY --from=build /app/target/*.jar app.jar
EXPOSE 9091
ENTRYPOINT ["java", "-jar", "app.jar"]
